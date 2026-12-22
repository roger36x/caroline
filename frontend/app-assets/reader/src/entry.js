// Caroline 内置纯阅读器：落盘书架 + 磨砂毛玻璃左侧目录抽屉 + EPUB / PDF / MOBI / AZW3 / KF8 / FB2 / CBZ / TXT
import "foliate-js/view.js";
import * as pdfjsLib from "pdfjs-dist";

const VENDOR = "/app-assets/reader/vendor";
pdfjsLib.GlobalWorkerOptions.workerSrc = `${VENDOR}/pdf.worker.min.mjs`;

const ACCEPT_EXTS = new Set(["epub", "pdf", "mobi", "azw3", "kf8", "fb2", "cbz", "txt"]);
// macOS WKWebView 拖入或选取目录型 .epub 包时会自动压缩为 .epub.zip / .zip，交由后端解包重封装。
const UPLOAD_EXTS = new Set([...ACCEPT_EXTS, "zip"]);
const PREF_KEY = "caroline_reader_prefs_v2";
const API_BASE = "/workbench/reader/books";

const THEMES = {
  charcoal: {
    name: "炭夜", scheme: "dark",
    bg: "#151516", chrome: "#151516", panel: "#1d1d1f", inset: "#171719",
    fg: "#d8d6d0", strong: "#eeece6", muted: "#87857f", faint: "#5e5d58",
    line: "rgba(255,255,255,.075)", lineStrong: "rgba(255,255,255,.125)",
    hover: "rgba(255,255,255,.055)", active: "rgba(255,255,255,.09)",
    accent: "#7294cc", quoteBg: "rgba(255,255,255,.032)",
    tocBg: "rgba(26,26,28,.92)", tocBorder: "rgba(255,255,255,.11)",
    tocShadow: "0 22px 52px rgba(0,0,0,.48), 0 2px 10px rgba(0,0,0,.24), inset 0 1px 0 rgba(255,255,255,.06)",
    tocActive: "rgba(255,255,255,.09)",
  },
  slate: {
    name: "墨灰", scheme: "dark",
    bg: "#232629", chrome: "#232629", panel: "#2a2e32", inset: "#1d2023",
    fg: "#cfd4d8", strong: "#e8ecef", muted: "#899199", faint: "#636a71",
    line: "rgba(255,255,255,.08)", lineStrong: "rgba(255,255,255,.13)",
    hover: "rgba(255,255,255,.055)", active: "rgba(255,255,255,.09)",
    accent: "#7ea1d6", quoteBg: "rgba(255,255,255,.038)",
    tocBg: "rgba(36,40,45,.92)", tocBorder: "rgba(255,255,255,.12)",
    tocShadow: "0 22px 52px rgba(0,0,0,.42), 0 2px 10px rgba(0,0,0,.20), inset 0 1px 0 rgba(255,255,255,.06)",
    tocActive: "rgba(255,255,255,.095)",
  },
  sepia: {
    name: "暖纸", scheme: "light",
    bg: "#f4ede0", chrome: "#f4ede0", panel: "#faf5eb", inset: "#ebe2d1",
    fg: "#332a20", strong: "#1e1811", muted: "#857664", faint: "#a99b88",
    line: "rgba(66,50,30,.095)", lineStrong: "rgba(66,50,30,.15)",
    hover: "rgba(66,50,30,.048)", active: "rgba(66,50,30,.085)",
    accent: "#496ea3", quoteBg: "rgba(66,50,30,.04)",
    tocBg: "rgba(249,244,234,.94)", tocBorder: "rgba(60,44,24,.12)",
    tocShadow: "0 18px 44px rgba(42,30,14,.12), 0 2px 10px rgba(42,30,14,.05), inset 0 1px 0 rgba(255,255,255,.65)",
    tocActive: "rgba(60,44,24,.075)",
  },
  white: {
    name: "素白", scheme: "light",
    bg: "#fbfbfb", chrome: "#fbfbfb", panel: "#ffffff", inset: "#f1f1f2",
    fg: "#232325", strong: "#111113", muted: "#76767c", faint: "#a2a2a8",
    line: "rgba(0,0,0,.075)", lineStrong: "rgba(0,0,0,.125)",
    hover: "rgba(0,0,0,.042)", active: "rgba(0,0,0,.08)",
    accent: "#3968a8", quoteBg: "rgba(0,0,0,.03)",
    tocBg: "rgba(255,255,255,.94)", tocBorder: "rgba(0,0,0,.09)",
    tocShadow: "0 18px 44px rgba(0,0,0,.10), 0 2px 10px rgba(0,0,0,.04), inset 0 1px 0 rgba(255,255,255,.75)",
    tocActive: "rgba(0,0,0,.065)",
  },
};

const FONT_FAMILIES = {
  serif: '"Iowan Old Style", "New York", Georgia, "Source Han Serif CN VF", "Songti SC", "STSong", "Noto Serif CJK SC", serif',
  sans: 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", sans-serif',
  kai: 'Georgia, "Kaiti SC", "STKaiti", "KaiTi", "Songti SC", serif',
};

const WIDTH_MAP = { narrow: 580, medium: 680, wide: 790 };

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

function hostWindow() {
  try {
    if (window.top && window.top !== window && window.top.location.origin === location.origin) {
      return window.top;
    }
  } catch {}
  return parent && parent !== window ? parent : null;
}

function hostScheme() {
  try {
    const hw = hostWindow();
    if (hw?.document?.documentElement?.dataset?.theme) {
      return hw.document.documentElement.dataset.theme === "light" ? "light" : "dark";
    }
  } catch {}
  const q = new URLSearchParams(location.search).get("theme");
  if (q === "light" || q === "dark") return q;
  return matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function loadPrefs() {
  const def = {
    theme: hostScheme() === "light" ? "white" : "charcoal",
    themePinned: false,
    font: "serif",
    fontSize: 17,
    lineHeight: 1.82,
    width: "medium",
    flow: "scrolled",
    pdfZoom: 1.0,
    pdfDark: true,
  };
  try {
    const saved = JSON.parse(localStorage.getItem(PREF_KEY) || "null");
    if (saved && typeof saved === "object") {
      const merged = { ...def, ...saved };
      if (!merged.themePinned) {
        merged.theme = hostScheme() === "light" ? "white" : "charcoal";
      }
      if (!THEMES[merged.theme]) merged.theme = def.theme;
      return merged;
    }
  } catch {}
  return def;
}

function savePrefs(p) {
  try { localStorage.setItem(PREF_KEY, JSON.stringify(p)); } catch {}
}

function extOf(name) {
  const s = String(name || "").toLowerCase();
  if (s.endsWith(".fb2.zip")) return "fb2";
  if (s.endsWith(".epub.zip")) return "epub";
  const i = s.lastIndexOf(".");
  return i >= 0 ? s.slice(i + 1) : "";
}

function isZipUpload(name) {
  const s = String(name || "").toLowerCase();
  return s.endsWith(".zip") && !s.endsWith(".fb2.zip");
}

function baseName(p) {
  return String(p || "").replace(/\\/g, "/").split("/").filter(Boolean).pop() || "未命名书籍";
}

function fmtMeta(x) {
  if (!x) return "";
  if (typeof x === "string") return x.trim();
  if (Array.isArray(x)) return x.map(fmtMeta).filter(Boolean).join("、");
  if (typeof x === "object") return fmtMeta(x.name || Object.values(x)[0]);
  return "";
}

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---- 后端落盘书架 API ----
async function apiListBooks() {
  const r = await fetch(API_BASE, { cache: "no-store" });
  if (!r.ok) throw new Error(`读取书架失败（HTTP ${r.status}）`);
  return r.json();
}

async function apiImportBook(file) {
  const url = `${API_BASE}?name=${encodeURIComponent(file.name)}`;
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || !data.book) throw new Error(data.error || `导入失败（HTTP ${r.status}）`);
  return data.book;
}

async function apiImportLocalPath(filePath) {
  const r = await fetch(`${API_BASE}/import-path`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: filePath }),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || !data.book) throw new Error(data.error || `导入失败（HTTP ${r.status}）`);
  return data.book;
}

async function apiRegisterWorkspace(root, path, base = "", name = "") {
  const r = await fetch(`${API_BASE}/workspace`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ root, path, base, name }),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || !data.book) throw new Error(data.error || `登记书籍失败（HTTP ${r.status}）`);
  return data.book;
}

async function apiUpdateBook(id, patch, { keepalive = false } = {}) {
  try {
    await fetch(`${API_BASE}/${encodeURIComponent(id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
      keepalive,
    });
  } catch {}
}

async function apiDeleteBook(id) {
  const r = await fetch(`${API_BASE}/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!r.ok) {
    const data = await r.json().catch(() => ({}));
    throw new Error(data.error || "移除失败");
  }
}

async function apiUploadCover(id, blob) {
  if (!blob || !blob.size) return false;
  try {
    const r = await fetch(`${API_BASE}/${encodeURIComponent(id)}/cover`, {
      method: "POST",
      headers: { "Content-Type": blob.type || "image/jpeg" },
      body: blob,
    });
    return r.ok;
  } catch {
    return false;
  }
}

// 宿主在“最大化 / 收进侧栏”时用 appendChild 搬动 iframe，WebKit 会整页重载，
// 内存里的“正在读哪本、读到哪”随之丢失，阅读器回到书架。被搬动的 iframe 仍是同一个
// 元素，所以把当前书和最新位置记在宿主 iframe 元素上：按面板实例隔离，面板关掉即消失，
// 不会让下次新开的阅读器打开旧书。
function hostFrame() {
  try { return window.frameElement || null; } catch { return null; }
}
function readFrameState() {
  try {
    const raw = hostFrame()?.dataset?.readerState;
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}
function writeFrameState(state) {
  const el = hostFrame();
  if (!el) return;
  try {
    if (state) el.dataset.readerState = JSON.stringify(state);
    else delete el.dataset.readerState;
  } catch {}
}

// 左右翻页箭头占据距边 10px、宽 38px；正文至少要让出这么宽，窄窗口下才不会压字。
const EDGE_NAV_CLEAR_PX = 58;
// 滚动模式下右箭头再往里移 10px 避开滚动条，正文也要多让出这段。
const SCROLLBAR_CLEAR_PX = 10;
// 面板收起、切换时会被压到几乎没有高度或宽度。此时看不到正文，引擎只能报出章节开头，
// 不能拿它覆盖真实的阅读位置；恢复尺寸后引擎会自己回到原处。
const MIN_READABLE_PX = 160;

// 解析 getComputedStyle 返回的 rgb()/rgba() 颜色，计算感知亮度（0..1）用于深色/暖纸模式适配。
function parseCssColor(raw) {
  const m = String(raw || "").match(/rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+))?\s*\)/i);
  if (!m) return null;
  const r = Number(m[1]), g = Number(m[2]), b = Number(m[3]);
  const a = m[4] === undefined ? 1 : Number(m[4]);
  if (![r, g, b, a].every(Number.isFinite)) return null;
  return { r, g, b, a, lum: (0.299 * r + 0.587 * g + 0.114 * b) / 255 };
}

const SURFACE_SKIP_TAGS = new Set([
  "HTML", "BODY", "IMG", "SVG", "CANVAS", "VIDEO", "PICTURE", "AUDIO", "IFRAME", "HR", "BR",
  "BLOCKQUOTE", "PRE", "CODE",
]);
const SURFACE_INLINE_TAGS = new Set([
  "SPAN", "EM", "STRONG", "B", "I", "U", "MARK", "SMALL", "SUB", "SUP", "ABBR", "CITE", "Q", "S", "DEL", "INS", "A",
]);

// 适配 EPUB 自带的浅色底块/边框/暗色文字：通过可逆 data-cr-* 属性切换，不覆写作者内联样式，
// 避免深色模式下出现“白底浅灰字”，同时保留提示框、边栏卡片等块级视觉层次。
function adaptDocumentSurfaces(doc, t) {
  const win = doc?.defaultView;
  if (!win || !doc?.body) return;
  for (const el of doc.body.querySelectorAll("[data-cr-surface],[data-cr-border],[data-cr-ink]")) {
    el.removeAttribute("data-cr-surface");
    el.removeAttribute("data-cr-border");
    el.removeAttribute("data-cr-ink");
  }
  const isDark = t?.scheme === "dark";
  const isSepia = t?.scheme === "light" && String(t?.bg || "").toLowerCase() !== "#fbfbfb";
  if (!isDark && !isSepia) return;

  for (const el of doc.body.querySelectorAll("*")) {
    if (el.closest?.("svg")) continue;
    const tag = String(el.tagName || "").toUpperCase();
    const cs = win.getComputedStyle(el);
    if (!cs) continue;

    if (!SURFACE_SKIP_TAGS.has(tag)) {
      const bg = parseCssColor(cs.backgroundColor);
      if (bg && bg.a > 0.05) {
        if ((isDark && bg.lum > 0.45) || (isSepia && bg.lum > 0.94)) {
          el.setAttribute("data-cr-surface", SURFACE_INLINE_TAGS.has(tag) ? "inline" : "card");
        }
      }
      if (isDark) {
        const sides = [
          [cs.borderTopWidth, cs.borderTopColor],
          [cs.borderRightWidth, cs.borderRightColor],
          [cs.borderBottomWidth, cs.borderBottomColor],
          [cs.borderLeftWidth, cs.borderLeftColor],
        ];
        const needsBorderFix = sides.some(([w, col]) => {
          if (!(parseFloat(w) > 0)) return false;
          const bc = parseCssColor(col);
          return Boolean(bc && bc.a > 0.05 && (bc.lum < 0.28 || bc.lum > 0.82));
        });
        if (needsBorderFix) el.setAttribute("data-cr-border", "1");
      }
    }

    if (isDark && tag !== "A" && !SURFACE_SKIP_TAGS.has(tag)) {
      const fg = parseCssColor(cs.color);
      if (fg && fg.a > 0.05 && fg.lum < 0.45) {
        el.setAttribute("data-cr-ink", "fg");
      }
    }
  }
}

class CarolineReader {
  constructor() {
    this.prefs = loadPrefs();
    this.books = [];
    this.booksDir = "";
    this.current = null;
    this.engine = null;
    this.loadSeq = 0;
    this.saveTimer = 0;
    this.pendingSave = null;
    this.toastTimer = 0;

    this.applyTheme();
    this.bindUI();
    this.watchHost();
    window.addEventListener("pagehide", () => this.flushProgressSave({ keepalive: true }));
    this.boot();
  }

  // 首次打开文本书才取字体索引；各章是独立的 blob: 文档，共享索引但不共享样式表。
  async prepareFonts() {
    if (this.fontCss) return;
    const url = new URL("fonts/reader.css", import.meta.url);
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const css = await response.text();
      if (!css.includes("@font-face")) throw new Error("字体索引无效");
      if (this.fontCss) return;
      this.fontCss = css.replace(/url\(['"]\.\/([\w-]+\.woff2)['"]\)/g,
        (_, file) => `url("${new URL(file, url).href}")`);
      this.attachFonts(document);
    } catch (err) {
      console.error("阅读器字体索引加载失败", err);
      this.toast("内置字体加载失败，暂用系统字体");
    }
  }

  attachFonts(doc) {
    if (!this.fontCss) return;
    const style = doc.createElementNS("http://www.w3.org/1999/xhtml", "style");
    style.textContent = this.fontCss;
    doc.fonts?.addEventListener("loadingerror", (event) => {
      if (event.fontfaces.some((face) => /Source Han Serif CN VF/.test(face.family))) {
        this.toast("阅读器字体分片加载失败，请检查连接后重新打开书籍");
      }
    });
    (doc.head || doc.documentElement).appendChild(style);
  }

  themeObj() {
    return THEMES[this.prefs.theme] || THEMES.charcoal;
  }

  applyTheme() {
    const t = this.themeObj();
    const s = document.documentElement.style;
    document.documentElement.dataset.scheme = t.scheme;
    s.setProperty("--bg", t.bg);
    s.setProperty("--chrome", t.chrome);
    s.setProperty("--panel", t.panel);
    s.setProperty("--inset", t.inset);
    s.setProperty("--fg", t.fg);
    s.setProperty("--strong", t.strong);
    s.setProperty("--muted", t.muted);
    s.setProperty("--faint", t.faint);
    s.setProperty("--line", t.line);
    s.setProperty("--line-strong", t.lineStrong);
    s.setProperty("--hover", t.hover);
    s.setProperty("--active", t.active);
    s.setProperty("--accent", t.accent);
    s.setProperty("--quote-bg", t.quoteBg);
    s.setProperty("--toc-bg", t.tocBg);
    s.setProperty("--toc-border", t.tocBorder);
    s.setProperty("--toc-shadow", t.tocShadow);
    s.setProperty("--toc-active", t.tocActive);
    this.engine?.applyStyle?.(t, this.prefs);
  }

  toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.hidden = false;
    el.classList.add("show");
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      el.classList.remove("show");
      setTimeout(() => { el.hidden = true; }, 160);
    }, 2200);
  }

  setStatus(text, isError = false) {
    const el = $("#rd-loading");
    if (!text) {
      el.hidden = true;
      el.classList.remove("err");
      return;
    }
    el.textContent = text;
    el.classList.toggle("err", !!isError);
    el.hidden = false;
  }

  notifyHostUsed() {
    try { hostWindow()?.postMessage({ type: "app-used" }, location.origin); } catch {}
  }

  watchHost() {
    try {
      const hw = hostWindow();
      const h = hw?.document?.documentElement;
      if (h) {
        new MutationObserver(() => {
          if (this.prefs.themePinned) return;
          const next = h.dataset.theme === "light" ? "white" : "charcoal";
          if (next !== this.prefs.theme) {
            this.prefs.theme = next;
            this.syncControls();
            this.applyTheme();
          }
        }).observe(h, { attributes: true, attributeFilter: ["data-theme"] });
      }
    } catch {}

    window.addEventListener("message", (e) => {
      if (e.origin !== location.origin) return;
      const d = e.data || {};
      if (d.type === "caroline-reader-open" && d.path) {
        this.openWorkspacePath(d.root || "", d.path, "", d.name || "");
      } else if (d.type === "caroline-reader-drag") {
        $("#drop-mask").hidden = !d.active;
      } else if (d.type === "caroline-reader-drop-paths" && Array.isArray(d.paths)) {
        $("#drop-mask").hidden = true;
        this.importLocalPaths(d.paths);
      }
    });
  }

  // 拖入文件:遮罩显示后接收指针事件,松手落在本文档;正文 iframe(foliate 章节文档)也绑定,
  // 直接拖到正文上时先显示遮罩。遮罩若放行指针事件,drop 会落进没人接收的正文文档,松手后无反应。
  bindFileDrop(win) {
    const dropMask = $("#drop-mask");
    const hasFiles = (dt) => {
      if (!dt) return false;
      try {
        if (Array.from(dt.types || []).includes("Files")) return true;
        if (Array.from(dt.items || []).some((x) => x.kind === "file")) return true;
      } catch {}
      return false;
    };
    const isTop = win === window;
    win.addEventListener("dragenter", (e) => {
      if (!hasFiles(e.dataTransfer)) return;
      e.preventDefault();
      if (isTop) this.dragDepth = (this.dragDepth || 0) + 1;
      dropMask.hidden = false;
    }, true);
    win.addEventListener("dragover", (e) => {
      if (!hasFiles(e.dataTransfer)) return;
      e.preventDefault();
      try { e.dataTransfer.dropEffect = "copy"; } catch {}
      dropMask.hidden = false;
    }, true);
    if (isTop) {
      win.addEventListener("dragleave", () => {
        this.dragDepth = Math.max(0, (this.dragDepth || 0) - 1);
        if (!this.dragDepth) dropMask.hidden = true;
      }, true);
    }
    win.addEventListener("drop", (e) => {
      const dt = e.dataTransfer;
      if (!hasFiles(dt)) return;
      e.preventDefault();
      this.dragDepth = 0;
      dropMask.hidden = true;
      const files = Array.from(dt?.files || []);
      if (!files.length) {
        console.warn("[reader] drop without files", Array.from(dt?.types || []));
        this.toast("没有读到拖入的文件，请改用“打开”按钮导入");
        return;
      }
      this.importDroppedFiles(files);
    }, true);
  }

  bindUI() {
    const fileInput = $("#file-input");
    $("#btn-open").addEventListener("click", () => fileInput.click());
    $("#btn-shelf-open")?.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      const f = fileInput.files?.[0];
      fileInput.value = "";
      if (f) this.importAndOpen(f);
    });

    this.bindFileDrop(window);

    $("#btn-shelf").addEventListener("click", () => this.showShelf());

    const toggleToc = (e) => {
      if (!this.current) return;
      e?.stopPropagation?.();
      this.setTypoOpen(false);
      this.setTocOpen($("#toc-drawer").hidden);
    };
    $("#btn-toc").addEventListener("click", toggleToc);
    $("#toc-close").addEventListener("click", () => this.setTocOpen(false));
    $("#running-head").addEventListener("click", (e) => {
      if (this.current) toggleToc(e);
    });

    $("#btn-typo").addEventListener("click", (e) => {
      e.stopPropagation();
      this.setTocOpen(false);
      this.setTypoOpen($("#typo-pop").hidden);
    });

    document.addEventListener("click", (e) => {
      if (!e.target.closest("#typo-pop") && !e.target.closest("#btn-typo")) this.setTypoOpen(false);
      if (!e.target.closest("#toc-drawer") && !e.target.closest("#btn-toc") && !e.target.closest("#running-head")) {
        this.setTocOpen(false);
      }
    });

    $("#edge-prev").addEventListener("click", () => this.engine?.prev?.());
    $("#edge-next").addEventListener("click", () => this.engine?.next?.());
    $("#folio-prev").addEventListener("click", () => this.engine?.prev?.());
    $("#folio-next").addEventListener("click", () => this.engine?.next?.());

    const slider = $("#progress");
    slider.addEventListener("input", () => {
      const f = parseFloat(slider.value);
      $("#progress-fill").style.width = `${(f * 100).toFixed(2)}%`;
      $("#folio-pct").textContent = `${Math.round(f * 100)}%`;
    });
    slider.addEventListener("change", () => {
      this.engine?.goToFraction?.(parseFloat(slider.value));
    });

    $$("[data-theme-pick]").forEach((b) => b.addEventListener("click", () => {
      this.prefs.theme = b.dataset.themePick;
      this.prefs.themePinned = true;
      savePrefs(this.prefs);
      this.syncControls();
      this.applyTheme();
    }));
    $$("[data-font-pick]").forEach((b) => {
      $(".glyph", b).style.fontFamily = FONT_FAMILIES[b.dataset.fontPick];
      b.addEventListener("click", () => this.setPref("font", b.dataset.fontPick));
    });
    $$("[data-width-pick]").forEach((b) => b.addEventListener("click", () => this.setPref("width", b.dataset.widthPick)));
    $$("[data-flow-pick]").forEach((b) => b.addEventListener("click", () => this.setPref("flow", b.dataset.flowPick)));
    $$("[data-pdf-dark]").forEach((b) => b.addEventListener("click", () => this.setPref("pdfDark", b.dataset.pdfDark === "1")));

    $("#fs-dec").addEventListener("click", () => this.setPref("fontSize", Math.max(13, this.prefs.fontSize - 1)));
    $("#fs-inc").addEventListener("click", () => this.setPref("fontSize", Math.min(24, this.prefs.fontSize + 1)));
    $("#lh-dec").addEventListener("click", () => this.setPref("lineHeight", Math.max(1.45, +(this.prefs.lineHeight - 0.1).toFixed(2))));
    $("#lh-inc").addEventListener("click", () => this.setPref("lineHeight", Math.min(2.2, +(this.prefs.lineHeight + 0.1).toFixed(2))));
    $("#zoom-dec").addEventListener("click", () => this.setPref("pdfZoom", Math.max(0.6, +(this.prefs.pdfZoom - 0.15).toFixed(2))));
    $("#zoom-inc").addEventListener("click", () => this.setPref("pdfZoom", Math.min(2.2, +(this.prefs.pdfZoom + 0.15).toFixed(2))));
    $("#zoom-fit").addEventListener("click", () => this.setPref("pdfZoom", 1.0));

    document.addEventListener("keydown", (e) => this.handleKeydown(e));
    this.syncControls();
  }

  setPref(key, val) {
    this.prefs[key] = val;
    savePrefs(this.prefs);
    this.syncControls();
    this.applyTheme();
  }

  setTocOpen(open) {
    const drawer = $("#toc-drawer");
    drawer.hidden = !open;
    document.body.classList.toggle("toc-open", open);
    $("#btn-toc").classList.toggle("active", open);
    if (open) {
      this.syncTocHeader();
      const active = drawer.querySelector(".toc-row.active");
      active?.scrollIntoView({ block: "nearest" });
    }
  }

  syncTocHeader() {
    $("#toc-title").textContent = this.current?.title || this.current?.filename || "目录";
    $("#toc-author").textContent = this.current?.author || "";
  }

  setTypoOpen(open) {
    $("#typo-pop").hidden = !open;
    $("#btn-typo").classList.toggle("active", open);
  }

  handleKeydown(e) {
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "Escape") {
      this.setTocOpen(false);
      this.setTypoOpen(false);
    } else if (e.key === "ArrowLeft" && this.current && this.engine) {
      e.preventDefault();
      this.engine.prev?.();
    } else if (e.key === "ArrowRight" && this.current && this.engine) {
      e.preventDefault();
      this.engine.next?.();
    }
  }

  syncControls() {
    $$("[data-theme-pick]").forEach((b) => b.classList.toggle("active", b.dataset.themePick === this.prefs.theme));
    $$("[data-font-pick]").forEach((b) => b.classList.toggle("active", b.dataset.fontPick === this.prefs.font));
    $$("[data-width-pick]").forEach((b) => b.classList.toggle("active", b.dataset.widthPick === this.prefs.width));
    $$("[data-flow-pick]").forEach((b) => b.classList.toggle("active", b.dataset.flowPick === this.prefs.flow));
    $$("[data-pdf-dark]").forEach((b) => b.classList.toggle("active", (b.dataset.pdfDark === "1") === !!this.prefs.pdfDark));
    $("#fs-val").textContent = `${this.prefs.fontSize}`;
    $("#lh-val").textContent = this.prefs.lineHeight.toFixed(2);
    $("#zoom-val").textContent = `${Math.round(this.prefs.pdfZoom * 100)}%`;
    const isPdf = this.engine?.kind === "pdf";
    $$(".rd-only-book").forEach((el) => { el.hidden = isPdf; });
    $$(".rd-only-pdf").forEach((el) => { el.hidden = !isPdf; });
  }

  async boot() {
    await this.refreshShelf();
    const qs = new URLSearchParams(location.search);
    const qPath = qs.get("path") || "";
    const qRoot = qs.get("root") || "";
    const qBase = qs.get("base") || "";
    const saved = readFrameState();
    if (qPath) {
      await this.openWorkspacePath(qRoot, qPath, qBase, "", saved);
      return;
    }
    const book = saved?.id ? this.books.find((b) => b.id === saved.id) : null;
    if (book) {
      await this.openShelfBook(this.withSavedPosition(book, saved));
      return;
    }
    writeFrameState(null);
    this.showShelf(false);
  }

  // iframe 重载时，最后一次位置可能还没写到后端（防抖 500ms），以元素上记下的为准。
  withSavedPosition(book, saved) {
    if (!saved || saved.id !== book.id || saved.location === undefined) return book;
    return { ...book, location: saved.location, fraction: saved.fraction, chapter: saved.chapter };
  }

  async refreshShelf() {
    try {
      const data = await apiListBooks();
      this.books = Array.isArray(data.books) ? data.books : [];
      this.booksDir = data.books_dir || "";
    } catch {
      this.books = [];
    }
    this.renderShelf();
  }

  renderShelf() {
    const countEl = $("#shelf-count");
    if (countEl) countEl.textContent = this.books.length ? `${this.books.length} 本` : "";
    const dirEl = $("#shelf-dir");
    dirEl.textContent = this.booksDir ? this.booksDir.replace(/^\/Users\/[^/]+/, "~") : "";
    dirEl.title = this.booksDir ? `本机书架目录：${this.booksDir}（可直接把电子书放进该目录）` : "";

    const grid = $("#shelf-grid");
    grid.innerHTML = "";
    for (const book of this.books) {
      const wrap = document.createElement("div");
      wrap.className = "book-item";

      const card = document.createElement("button");
      card.type = "button";
      card.className = "book-card";
      const pct = Math.round((book.fraction || 0) * 100);
      const extLabel = String(book.ext || extOf(book.filename) || "").toUpperCase();
      const coverHtml = book.has_cover
        ? `<img class="book-cover-img" src="${API_BASE}/${encodeURIComponent(book.id)}/cover" alt="" loading="lazy">`
        : `<div class="book-cover-typo tone-${esc(book.cover_tone || "slate")}">
             <span class="bc-fmt">${esc(extLabel)}</span>
             <span class="bc-title">${esc(book.title || book.filename)}</span>
             <span class="bc-author">${esc(book.author || "")}</span>
           </div>`;

      card.innerHTML = `
        <div class="book-cover">
          ${coverHtml}
          <div class="book-spine" aria-hidden="true"></div>
        </div>
        <div class="book-meta">
          <div class="book-t">${esc(book.title || book.filename)}</div>
          <div class="book-sub">${esc(book.author || extLabel)} · ${pct > 0 ? pct + "%" : "未读"}</div>
          <div class="book-bar"><span style="width:${pct}%"></span></div>
        </div>
      `;
      card.addEventListener("click", () => this.openShelfBook(book));

      const del = document.createElement("button");
      del.type = "button";
      del.className = "book-del";
      del.setAttribute("aria-label", book.source === "library" ? "从书架删除" : "从书架移除记录");
      del.textContent = "×";
      del.addEventListener("click", async (e) => {
        e.stopPropagation();
        const msg = book.source === "library"
          ? `确定从本机书架删除《${book.title || book.filename}》吗？（会删除书架目录里的副本）`
          : `从书架移除《${book.title || book.filename}》的记录？（不删除原文件）`;
        if (!confirm(msg)) return;
        try {
          await apiDeleteBook(book.id);
          await this.refreshShelf();
        } catch (err) {
          this.toast(err?.message || "移除失败");
        }
      });

      wrap.append(card, del);
      grid.appendChild(wrap);
    }

    const addWrap = document.createElement("div");
    addWrap.className = "book-item";
    const add = document.createElement("button");
    add.type = "button";
    add.className = "book-card";
    add.innerHTML = `
      <div class="book-cover book-cover-add">
        <svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>
        <span>导入本地电子书</span>
        <small>EPUB · PDF · MOBI · TXT</small>
      </div>
      <div class="book-meta">
        <div class="book-t">添加到书架</div>
        <div class="book-sub">也可直接拖入文件至此</div>
      </div>
    `;
    add.addEventListener("click", () => $("#file-input").click());
    addWrap.appendChild(add);
    grid.appendChild(addWrap);
  }

  async showShelf(reload = true) {
    this.destroyEngine();
    this.current = null;
    writeFrameState(null);
    this.setTocOpen(false);
    this.setTypoOpen(false);
    document.body.classList.add("is-shelf");
    $("#shelf-view").hidden = false;
    $("#reader-view").hidden = true;
    $("#btn-shelf").hidden = true;
    $("#btn-toc").hidden = true;
    $("#btn-typo").hidden = true;
    const rh = $("#running-head");
    rh.textContent = "";
    rh.classList.remove("clickable");
    this.setStatus("");
    if (reload) await this.refreshShelf();
  }

  // 切书、回书架或页面卸载时，把防抖中的进度立即写出，不丢最后一次翻页。
  flushProgressSave({ keepalive = false } = {}) {
    clearTimeout(this.saveTimer);
    const pending = this.pendingSave;
    this.pendingSave = null;
    if (pending) apiUpdateBook(pending.id, pending.patch, { keepalive });
  }

  destroyEngine() {
    this.flushProgressSave();
    try { this.engine?.destroy?.(); } catch {}
    this.engine = null;
    $("#mount").innerHTML = "";
    $("#toc-list").innerHTML = "";
  }

  async importDroppedFiles(files) {
    const valid = files.filter((f) => UPLOAD_EXTS.has(extOf(f.name)));
    if (!valid.length) {
      const ext = extOf(files[0]?.name || "");
      this.toast(`暂不支持 .${ext || "未知"} 格式`);
      return;
    }
    if (valid.length === 1) {
      await this.importAndOpen(valid[0]);
      return;
    }
    this.toast(`正在导入 ${valid.length} 本书…`);
    let firstBook = null;
    let firstFile = null;
    let okCount = 0;
    let lastErr = "";
    for (const f of valid) {
      try {
        const book = await apiImportBook(f);
        if (!firstBook) { firstBook = book; firstFile = f; }
        okCount++;
      } catch (err) {
        lastErr = err?.message || "导入失败";
      }
    }
    await this.refreshShelf();
    if (okCount && firstBook) {
      this.toast(`已导入 ${okCount} 本书`);
      if (firstFile && !isZipUpload(firstFile.name)) {
        await this.openBookWithFile(firstBook, firstFile);
      } else {
        await this.openShelfBook(firstBook);
      }
    } else {
      this.toast(lastErr || "导入失败");
    }
  }

  async importLocalPaths(paths) {
    const list = (paths || []).map((p) => String(p || "").trim()).filter(Boolean);
    if (!list.length) return;
    const valid = list.filter((p) => UPLOAD_EXTS.has(extOf(p)));
    if (!valid.length) {
      const ext = extOf(list[0]);
      this.toast(`暂不支持 .${ext || "未知"} 格式`);
      return;
    }
    this.toast(valid.length === 1 ? `正在导入 ${baseName(valid[0])}…` : `正在导入 ${valid.length} 本书…`);
    let firstBook = null;
    let okCount = 0;
    let lastErr = "";
    for (const p of valid) {
      try {
        const book = await apiImportLocalPath(p);
        if (!firstBook) firstBook = book;
        okCount++;
      } catch (err) {
        lastErr = err?.message || "导入失败";
      }
    }
    await this.refreshShelf();
    if (firstBook) {
      if (okCount > 1) this.toast(`已导入 ${okCount} 本书`);
      await this.openShelfBook(firstBook);
    } else {
      this.toast(lastErr || "导入失败");
    }
  }

  async importAndOpen(file) {
    const ext = extOf(file.name);
    if (!UPLOAD_EXTS.has(ext)) {
      this.toast(`暂不支持 .${ext || "未知"} 格式`);
      return;
    }
    this.toast(`正在导入 ${file.name}…`);
    try {
      const book = await apiImportBook(file);
      await this.refreshShelf();
      if (isZipUpload(file.name)) {
        await this.openShelfBook(book);
      } else {
        await this.openBookWithFile(book, file);
      }
    } catch (err) {
      this.toast(err?.message || "导入失败");
    }
  }

  async openWorkspacePath(root, path, base = "", name = "", saved = null) {
    const rawPath = String(path || "");
    const cleanPath = rawPath.startsWith("/") ? rawPath : rawPath.replace(/^\/+/, "");
    const displayName = name || baseName(cleanPath);
    try {
      const book = await apiRegisterWorkspace(
        cleanPath.startsWith("/") ? "" : (root || ""),
        cleanPath,
        cleanPath.startsWith("/") ? "" : (base || ""),
        displayName,
      );
      await this.openShelfBook(this.withSavedPosition(book, saved));
    } catch (err) {
      this.toast(err?.message || "无法打开文件");
    }
  }

  async openShelfBook(book) {
    const seq = ++this.loadSeq;
    this.enterReaderChrome(book);
    this.setStatus(`正在打开 ${book.title || book.filename}…`);
    try {
      let url;
      if (book.source === "library") {
        url = `${API_BASE}/${encodeURIComponent(book.id)}/file`;
      } else {
        const params = new URLSearchParams({ raw: "1", path: book.path });
        if (book.root && !book.path.startsWith("/")) params.set("root", book.root);
        else if (book.base && !book.path.startsWith("/")) params.set("base", book.base);
        url = `/workbench/view?${params.toString()}`;
      }
      const res = await fetch(url);
      if (!res.ok) throw new Error(`文件读取失败（HTTP ${res.status}）`);
      const blob = await res.blob();
      if (seq !== this.loadSeq) return;
      const file = new File([blob], book.filename || `${book.title}.${book.ext}`, { type: blob.type || "" });
      await this.openBookWithFile(book, file, seq);
    } catch (err) {
      if (seq !== this.loadSeq) return;
      this.setStatus(`打开失败：${err?.message || err}`, true);
    }
  }

  enterReaderChrome(book) {
    this.destroyEngine();
    this.setTocOpen(false);
    this.setTypoOpen(false);
    document.body.classList.remove("is-shelf");
    $("#shelf-view").hidden = true;
    $("#reader-view").hidden = false;
    $("#btn-shelf").hidden = false;
    $("#btn-toc").hidden = false;
    $("#btn-typo").hidden = false;
    const rh = $("#running-head");
    rh.textContent = book.title || book.filename;
    rh.classList.add("clickable");
    $("#toc-title").textContent = book.title || book.filename || "目录";
    $("#toc-author").textContent = book.author || "";
  }

  async openBookWithFile(book, file, forcedSeq = null) {
    const seq = forcedSeq ?? ++this.loadSeq;
    if (forcedSeq === null) {
      this.enterReaderChrome(book);
      this.setStatus(`正在载入 ${book.title || book.filename}…`);
    }
    this.current = { ...book };
    writeFrameState({ id: book.id, location: book.location, fraction: book.fraction, chapter: book.chapter });
    const ext = (book.ext || extOf(file.name)).toLowerCase();
    try {
      if (ext !== "pdf" && ext !== "cbz") {
        await this.prepareFonts();
        if (seq !== this.loadSeq) return;
      }
      let engine;
      if (ext === "pdf") engine = await this.mountPdf(file, book, seq);
      else if (ext === "txt") engine = await this.mountTxt(file, book, seq);
      else engine = await this.mountFoliate(file, book, seq);
      if (seq !== this.loadSeq) {
        engine?.destroy?.();
        return;
      }
      this.engine = engine;
      this.setStatus("");
      this.syncControls();
      this.updateFolio(this.current.fraction || 0, this.current.chapter || "");
      this.notifyHostUsed();
      try { window.focus(); } catch {}
    } catch (err) {
      if (seq !== this.loadSeq) return;
      const msg = String(err?.message || err || "解析失败");
      const hint = /drm|encrypt|password/i.test(msg)
        ? "该文件可能带有 DRM 加密或密码保护，暂无法直接打开。"
        : `无法打开该文件：${msg}`;
      this.setStatus(hint, true);
    }
  }

  renderToc(items, onSelect) {
    const box = $("#toc-list");
    box.innerHTML = "";
    if (!items || !items.length) {
      box.innerHTML = '<div class="toc-empty">本书未提供目录</div>';
      return;
    }
    const walk = (list, depth) => {
      for (const item of list) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "toc-row";
        if (depth > 0) btn.style.paddingLeft = `${10 + Math.min(depth, 3) * 16}px`;
        const label = (item.label || item.title || "未命名章节").trim();
        btn.dataset.label = label;
        btn.innerHTML = `<span class="toc-dot" aria-hidden="true"></span><span class="toc-t">${esc(label)}</span>`;
        btn.addEventListener("click", () => {
          onSelect(item);
          this.setTocOpen(false);
        });
        box.appendChild(btn);
        if (item.subitems?.length) walk(item.subitems, depth + 1);
      }
    };
    walk(items, 0);
  }

  updateFolio(fraction, chapter, pageLabel = "") {
    const f = Math.max(0, Math.min(1, Number(fraction) || 0));
    $("#progress").value = String(f);
    $("#progress-fill").style.width = `${(f * 100).toFixed(2)}%`;
    $("#folio-pct").textContent = pageLabel || `${Math.round(f * 100)}%`;
    const ch = String(chapter || "").trim();
    const title = this.current?.title || this.current?.filename || "";
    $("#running-head").textContent = ch ? `${title}  ·  ${ch}` : title;
    $$("#toc-list .toc-row").forEach((el) => {
      el.classList.toggle("active", !!ch && el.dataset.label === ch);
    });
  }

  scheduleProgressSave({ location, fraction, chapter, pageLabel }) {
    if (!this.current) return;
    const { clientWidth = 0, clientHeight = 0 } = $("#mount") || {};
    if (clientWidth < MIN_READABLE_PX || clientHeight < MIN_READABLE_PX) return;
    if (location !== undefined) this.current.location = location;
    if (typeof fraction === "number" && !Number.isNaN(fraction)) {
      this.current.fraction = Math.max(0, Math.min(1, fraction));
    }
    if (chapter !== undefined) this.current.chapter = chapter || "";
    this.updateFolio(this.current.fraction || 0, this.current.chapter || "", pageLabel || "");

    const bid = this.current.id;
    const patch = {
      location: this.current.location,
      fraction: this.current.fraction,
      chapter: this.current.chapter,
    };
    writeFrameState({ id: bid, ...patch });
    clearTimeout(this.saveTimer);
    this.pendingSave = { id: bid, patch };
    this.saveTimer = setTimeout(() => this.flushProgressSave(), 500);
  }

  // =========================================================
  // Engine 1: foliate-js (EPUB / MOBI / AZW3 / KF8 / FB2 / CBZ)
  // =========================================================
  async mountFoliate(file, bookRec, seq) {
    const mount = $("#mount");
    const view = document.createElement("foliate-view");
    view.className = "foliate-el";
    mount.appendChild(view);

    await view.open(file);
    if (seq !== this.loadSeq) {
      try { view.close?.(); } catch {}
      return null;
    }

    const { book } = view;
    const metaTitle = fmtMeta(book.metadata?.title);
    const metaAuthor = fmtMeta(book.metadata?.author);
    const metaPatch = {};
    if (metaTitle && metaTitle !== this.current.title) {
      this.current.title = metaTitle;
      metaPatch.title = metaTitle;
    }
    if (metaAuthor && metaAuthor !== this.current.author) {
      this.current.author = metaAuthor;
      metaPatch.author = metaAuthor;
    }
    if (Object.keys(metaPatch).length) {
      apiUpdateBook(this.current.id, metaPatch);
      this.syncTocHeader();
    }

    // 首次打开时后台提取并缓存真实封面到本机 covers/
    if (!this.current.has_cover && typeof book.getCover === "function") {
      book.getCover().then((blob) => {
        if (blob && blob.size) apiUploadCover(this.current.id, blob).then((ok) => {
          if (ok && this.current) this.current.has_cover = true;
        });
      }).catch(() => {});
    }

    const buildCss = (t, prefs) => {
      const ff = FONT_FAMILIES[prefs.font] || FONT_FAMILIES.serif;
      return `
        @namespace epub "http://www.idpf.org/2007/ops";
        html {
          color-scheme: ${t.scheme};
          background: ${t.bg} !important;
          color: ${t.fg} !important;
        }
        body {
          background: ${t.bg} !important;
          color: ${t.fg} !important;
          --cr-reading-font: ${ff} !important;
          font-size: ${prefs.fontSize}px !important;
          line-height: ${prefs.lineHeight} !important;
          letter-spacing: 0.012em;
          -webkit-font-smoothing: antialiased;
        }
        h1, h2, h3, h4, h5, h6 { color: ${t.strong} !important; line-height: 1.38 !important; }
        p, li, dd, dt, td, th, figcaption, caption { color: ${t.fg} !important; line-height: ${prefs.lineHeight} !important; }
        p, li, dd { text-align: justify; }
        th, dt, strong, b { color: ${t.strong} !important; }
        blockquote {
          margin: 18px 0 !important; padding: 12px 16px !important;
          border-left: 2px solid ${t.accent} !important;
          background: ${t.quoteBg} !important; border-radius: 0 8px 8px 0;
        }
        table { border-color: ${t.lineStrong} !important; }
        th, td { border-color: ${t.line} !important; }
        hr { border-color: ${t.lineStrong} !important; }
        a, a:link, a:visited { color: ${t.accent} !important; }
        code, pre { background: ${t.quoteBg} !important; border-radius: 4px; }
        pre { white-space: pre-wrap !important; }
        img, svg { max-width: 100% !important; height: auto !important; }
        [data-cr-surface="card"] {
          background-color: ${t.panel} !important;
          background-image: none !important;
          border-color: ${t.lineStrong} !important;
          box-shadow: none !important;
        }
        [data-cr-surface="inline"] {
          background-color: ${t.active} !important;
        }
        [data-cr-border="1"] {
          border-color: ${t.lineStrong} !important;
        }
        [data-cr-ink="fg"] {
          color: ${t.fg} !important;
        }
      `;
    };

    const injectFallbackCss = (doc, cssText) => {
      if (!doc || doc.head || !doc.documentElement) return;
      let st = doc.getElementById("caroline-reader-style");
      if (!st) {
        st = doc.createElementNS("http://www.w3.org/1999/xhtml", "style");
        st.id = "caroline-reader-style";
        doc.documentElement.appendChild(st);
      }
      st.textContent = cssText;
    };

    // foliate 的 gap 只收百分比；按当前宽度把它抬到足以让开翻页箭头，宽窗口仍用默认值。
    const edgeSafeGap = (basePct, scrolled) => {
      const w = $("#mount")?.clientWidth || 0;
      if (!w) return `${basePct}%`;
      const clear = EDGE_NAV_CLEAR_PX + (scrolled ? SCROLLBAR_CLEAR_PX : 0);
      const need = Math.ceil((clear / w) * 1000) / 10;
      return `${Math.min(30, Math.max(basePct, need))}%`;
    };

    const applyStyle = (t, prefs) => {
      const isPag = prefs.flow === "paginated";
      const cssText = buildCss(t, prefs);
      view.renderer?.setAttribute("flow", isPag ? "paginated" : "scrolled");
      view.renderer?.setAttribute("max-inline-size", `${WIDTH_MAP[prefs.width] || 680}px`);
      view.renderer?.setAttribute("gap", edgeSafeGap(isPag ? 7 : 5, !isPag));
      const rv = $("#reader-view");
      if (rv) rv.dataset.flow = isPag ? "paginated" : "scrolled";
      view.renderer?.setAttribute("margin", isPag ? "32px" : "24px");
      view.renderer?.setStyles?.(cssText);
      try {
        for (const item of view.renderer?.getContents?.() || []) {
          injectFallbackCss(item?.doc, cssText);
          adaptDocumentSurfaces(item?.doc, t);
        }
      } catch {}
      const prevLabel = isPag ? "上一页" : "上一章";
      const nextLabel = isPag ? "下一页" : "下一章";
      $("#edge-prev").hidden = false;
      $("#edge-next").hidden = false;
      $("#edge-prev").setAttribute("aria-label", prevLabel);
      $("#edge-next").setAttribute("aria-label", nextLabel);
      $("#folio-prev").setAttribute("aria-label", prevLabel);
      $("#folio-next").setAttribute("aria-label", nextLabel);
    };

    view.addEventListener("load", ({ detail }) => {
      detail?.doc?.addEventListener("keydown", (e) => this.handleKeydown(e));
      const w = detail?.doc?.defaultView;
      if (w) this.bindFileDrop(w);
      const doc = detail?.doc;
      if (doc?.body && !view.isFixedLayout) {
        this.attachFonts(doc);
        // 仅改当前章节的显示副本。书内样式（甚至行内 !important）可以覆盖继承，
        // 因此正文节点只绑定一次变量；切换字体时只需更新 body 上的变量。
        const prose = "article, section, div, p, span, a, em, i, strong, b, font, blockquote, " +
          "h1, h2, h3, h4, h5, h6, li, dd, dt, td, th, figcaption, caption, ruby, rt";
        const preserve = 'pre, code, kbd, samp, svg, math, [role="img"], .icon';
        doc.body.style.setProperty("font-family", "var(--cr-reading-font)", "important");
        for (const el of doc.body.querySelectorAll(prose)) {
          if (!el.closest(preserve)) el.style.setProperty("font-family", "var(--cr-reading-font)", "important");
        }
      }
      const t = this.themeObj();
      applyStyle(t, this.prefs);
      if (doc) {
        if (!view.isFixedLayout && !doc.head) injectFallbackCss(doc, buildCss(t, this.prefs));
        adaptDocumentSurfaces(doc, t);
      }
    });

    // 打开过程中引擎会先停在章节开头，再跳到上次的位置；就绪之前的上报都不是阅读位置。
    let ready = false;
    const record = (detail) => {
      if (!ready || !detail) return;
      const { range, fraction } = detail;
      // 视口里没有完整的文字或元素（例如一张比窗口还高的图）时，引擎退回整章的 body，
      // 此时的位置和章节名都不可信，只有比例可用。
      if (range?.collapsed && range.startContainer?.localName === "body") {
        this.scheduleProgressSave({ location: null, fraction });
        return;
      }
      this.scheduleProgressSave({
        location: detail.cfi || null,
        fraction: fraction ?? 0,
        chapter: detail.tocItem?.label?.trim?.() || "",
      });
    };
    view.addEventListener("relocate", ({ detail }) => record(detail));

    // 引擎要等滚动停下才上报，且会略过打开后的第一次滚动；此时关闭就丢掉这段阅读。
    // 所以滚动中按视口顶部先记一次，停下后仍以引擎上报的为准。
    const recordScroll = () => {
      const r = view.renderer;
      if (!ready || !r?.scrolled || !(r.viewSize > 0)) return;
      const { doc, index } = r.getContents?.()[0] || {};
      const body = doc?.body?.getBoundingClientRect();
      const spans = view.getSectionFractions?.() || [];
      if (!body || !(spans[index + 1] >= spans[index])) return;
      const top = r.start + (parseFloat(r.getAttribute("margin")) || 0) + 1;
      const range = doc.caretRangeFromPoint?.(body.left + body.width / 2, top);
      if (!range || range.startContainer === doc.body) return;
      this.scheduleProgressSave({
        location: view.getCFI(index, range),
        fraction: spans[index] + (r.start / r.viewSize) * (spans[index + 1] - spans[index]),
      });
    };
    let scrollRaf = 0;
    view.renderer?.addEventListener("scroll", () => {
      cancelAnimationFrame(scrollRaf);
      scrollRaf = requestAnimationFrame(recordScroll);
    });

    this.renderToc(book.toc || [], (item) => { if (item.href) view.goTo(item.href); });
    applyStyle(this.themeObj(), this.prefs);
    const savedFraction = Number(bookRec.fraction) || 0;
    await view.init({
      lastLocation: bookRec.location || (savedFraction > 0 ? { fraction: savedFraction } : undefined),
    });
    applyStyle(this.themeObj(), this.prefs);
    ready = true;
    record(view.lastLocation);

    const goSection = (dir) => {
      const rtl = book.dir === "rtl";
      const step = rtl ? -dir : dir;
      if (step < 0) return view.renderer?.prevSection?.();
      return view.renderer?.nextSection?.();
    };

    let lastGap = "";
    const ro = new ResizeObserver(() => {
      const isPag = this.prefs.flow === "paginated";
      const next = edgeSafeGap(isPag ? 7 : 5, !isPag);
      if (next === lastGap) return;
      lastGap = next;
      view.renderer?.setAttribute("gap", next);
    });
    ro.observe($("#mount"));

    return {
      kind: "foliate",
      applyStyle,
      prev: () => (this.prefs.flow === "paginated" ? view.goLeft() : goSection(-1)),
      next: () => (this.prefs.flow === "paginated" ? view.goRight() : goSection(1)),
      goToFraction: (f) => view.goToFraction(f),
      destroy: () => { ready = false; cancelAnimationFrame(scrollRaf); ro.disconnect(); try { view.close?.(); } catch {} view.remove(); },
    };
  }

  // =========================================================
  // Engine 2: PDF.js
  // =========================================================
  async mountPdf(file, bookRec, seq) {
    const buf = await file.arrayBuffer();
    const pdf = await pdfjsLib.getDocument({
      data: new Uint8Array(buf),
      cMapUrl: `${VENDOR}/cmaps/`,
      cMapPacked: true,
      standardFontDataUrl: `${VENDOR}/standard_fonts/`,
    }).promise;
    if (seq !== this.loadSeq) { pdf.destroy(); return null; }

    try {
      const meta = await pdf.getMetadata();
      const t = meta?.info?.Title?.trim();
      const a = meta?.info?.Author?.trim();
      const patch = {};
      if (t && t !== this.current.title) { this.current.title = t; patch.title = t; }
      if (a && a !== this.current.author) { this.current.author = a; patch.author = a; }
      if (Object.keys(patch).length) apiUpdateBook(this.current.id, patch);
    } catch {}

    const mount = $("#mount");
    const scroller = document.createElement("div");
    scroller.className = "rd-pdf-scroll";
    mount.appendChild(scroller);

    const numPages = pdf.numPages;
    const pageEls = [];
    const renderedScale = new Map();
    const rendering = new Set();
    let currentPage = Math.max(1, Math.min(numPages, Number(bookRec.location) || 1));

    const firstPage = await pdf.getPage(1);
    const baseVp = firstPage.getViewport({ scale: 1 });
    const computeScale = (vp1) => {
      const avail = Math.max(320, scroller.clientWidth - 40);
      return Math.max(0.5, Math.min(1.6, avail / vp1.width) * (this.prefs.pdfZoom || 1.0));
    };

    for (let n = 1; n <= numPages; n++) {
      const wrap = document.createElement("div");
      wrap.className = "rd-pdf-page";
      wrap.dataset.page = String(n);
      const s = computeScale(baseVp);
      wrap.style.width = `${Math.round(baseVp.width * s)}px`;
      wrap.style.height = `${Math.round(baseVp.height * s)}px`;
      const tag = document.createElement("div");
      tag.className = "rd-pdf-num";
      tag.textContent = `${n} / ${numPages}`;
      wrap.appendChild(tag);
      scroller.appendChild(wrap);
      pageEls.push(wrap);
    }

    const renderPage = async (n) => {
      const wrap = pageEls[n - 1];
      if (!wrap || rendering.has(n)) return;
      const page = await pdf.getPage(n);
      const vp1 = page.getViewport({ scale: 1 });
      const scale = computeScale(vp1);
      if (renderedScale.get(n) && Math.abs(renderedScale.get(n) - scale) < 0.02) return;
      rendering.add(n);
      try {
        const vp = page.getViewport({ scale });
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        wrap.style.width = `${Math.round(vp.width)}px`;
        wrap.style.height = `${Math.round(vp.height)}px`;

        let canvas = wrap.querySelector("canvas");
        if (!canvas) {
          canvas = document.createElement("canvas");
          wrap.insertBefore(canvas, wrap.firstChild);
        }
        canvas.width = Math.round(vp.width * dpr);
        canvas.height = Math.round(vp.height * dpr);
        canvas.style.width = `${Math.round(vp.width)}px`;
        canvas.style.height = `${Math.round(vp.height)}px`;
        const ctx = canvas.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        await page.render({ canvasContext: ctx, viewport: vp }).promise;

        wrap.querySelector(".rd-pdf-text")?.remove();
        const textDiv = document.createElement("div");
        textDiv.className = "rd-pdf-text";
        textDiv.style.setProperty("--scale-factor", String(scale));
        wrap.appendChild(textDiv);
        const tc = await page.getTextContent();
        if (typeof pdfjsLib.TextLayer === "function") {
          await new pdfjsLib.TextLayer({ textContentSource: tc, container: textDiv, viewport: vp }).render();
        }
        renderedScale.set(n, scale);
      } catch {} finally {
        rendering.delete(n);
      }
    };

    const observer = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) renderPage(Number(e.target.dataset.page));
    }, { root: scroller, rootMargin: "600px 0px" });
    pageEls.forEach((el) => observer.observe(el));

    const updateVisible = () => {
      const top = scroller.scrollTop + scroller.clientHeight * 0.25;
      let best = 1;
      for (let i = 0; i < pageEls.length; i++) {
        if (pageEls[i].offsetTop <= top) best = i + 1; else break;
      }
      currentPage = best;
      const frac = numPages > 1 ? (best - 1) / (numPages - 1) : 1;
      this.scheduleProgressSave({ location: best, fraction: frac, pageLabel: `${best} / ${numPages}` });
    };

    let raf = 0;
    scroller.addEventListener("scroll", () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(updateVisible);
    }, { passive: true });

    const goToPage = (n) => {
      const target = Math.max(1, Math.min(numPages, Math.round(n)));
      pageEls[target - 1]?.scrollIntoView({ behavior: "auto", block: "start" });
      currentPage = target;
      renderPage(target);
      updateVisible();
    };

    try {
      const outline = await pdf.getOutline();
      const mapOutline = (rows) => (rows || []).map((r) => ({ label: r.title, dest: r.dest, subitems: mapOutline(r.items) }));
      this.renderToc(mapOutline(outline), async (item) => {
        if (!item.dest) return;
        try {
          const dest = typeof item.dest === "string" ? await pdf.getDestination(item.dest) : item.dest;
          if (Array.isArray(dest) && dest[0]) goToPage((await pdf.getPageIndex(dest[0])) + 1);
        } catch {}
      });
    } catch {
      this.renderToc([], () => {});
    }

    const applyStyle = (t, prefs) => {
      scroller.classList.toggle("pdf-dark-invert", t.scheme === "dark" && !!prefs.pdfDark);
      $("#edge-prev").hidden = true;
      $("#edge-next").hidden = true;
      renderedScale.clear();
      for (let n = Math.max(1, currentPage - 1); n <= Math.min(numPages, currentPage + 2); n++) renderPage(n);
    };
    applyStyle(this.themeObj(), this.prefs);
    goToPage(currentPage);

    return {
      kind: "pdf",
      applyStyle,
      prev: () => goToPage(currentPage - 1),
      next: () => goToPage(currentPage + 1),
      goToFraction: (f) => goToPage(1 + Math.round(f * (numPages - 1))),
      destroy: () => { observer.disconnect(); cancelAnimationFrame(raf); try { pdf.destroy(); } catch {} },
    };
  }

  // =========================================================
  // Engine 3: TXT（自动 UTF-8 / GB18030 解码 + 章节目录）
  // =========================================================
  async mountTxt(file, bookRec, seq) {
    const buf = await file.arrayBuffer();
    if (seq !== this.loadSeq) return null;
    let text;
    try { text = new TextDecoder("utf-8", { fatal: true }).decode(buf); }
    catch { try { text = new TextDecoder("gb18030").decode(buf); } catch { text = new TextDecoder("utf-8").decode(buf); } }

    const mount = $("#mount");
    const scroller = document.createElement("div");
    scroller.className = "txt-scroll";
    const article = document.createElement("article");
    article.className = "txt-article";
    scroller.appendChild(article);
    mount.appendChild(scroller);

    const headingRe = /^(?:第[零一二三四五六七八九十百千万0-9]+[章节卷回部篇节][^\n]{0,44}|(?:Chapter|CHAPTER|Part|PART|Section)\s+[0-9IVXLC]+[^\n]{0,44}|#{1,3}\s+[^\n]{1,60})$/;
    const toc = [];
    const frag = document.createDocumentFragment();
    let para = [];
    const flush = () => {
      if (!para.length) return;
      const p = document.createElement("p");
      p.textContent = para.join("\n");
      frag.appendChild(p);
      para = [];
    };

    for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
      const line = raw.trim();
      if (!line) { flush(); continue; }
      if (headingRe.test(line)) {
        flush();
        const h = document.createElement("h1");
        h.textContent = line.replace(/^#{1,3}\s+/, "");
        frag.appendChild(h);
        toc.push({ label: h.textContent, el: h });
      } else {
        para.push(raw);
      }
    }
    flush();
    article.appendChild(frag);
    this.renderToc(toc, (it) => it.el.scrollIntoView({ behavior: "smooth", block: "start" }));

    const applyStyle = (_t, prefs) => {
      article.style.fontFamily = FONT_FAMILIES[prefs.font] || FONT_FAMILIES.serif;
      article.style.fontSize = `${prefs.fontSize}px`;
      article.style.lineHeight = String(prefs.lineHeight);
      article.style.maxWidth = `${WIDTH_MAP[prefs.width] || 680}px`;
      $("#edge-prev").hidden = true;
      $("#edge-next").hidden = true;
    };
    applyStyle(this.themeObj(), this.prefs);

    const update = () => {
      const maxS = Math.max(1, scroller.scrollHeight - scroller.clientHeight);
      const frac = Math.max(0, Math.min(1, scroller.scrollTop / maxS));
      let ch = "";
      const refTop = scroller.scrollTop + 72;
      for (const it of toc) { if (it.el.offsetTop <= refTop) ch = it.label; else break; }
      this.scheduleProgressSave({ location: frac, fraction: frac, chapter: ch });
    };

    let raf = 0;
    scroller.addEventListener("scroll", () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(update); }, { passive: true });
    const goToFraction = (f) => {
      scroller.scrollTop = Math.round(Math.max(0, Math.min(1, f)) * Math.max(1, scroller.scrollHeight - scroller.clientHeight));
      update();
    };
    requestAnimationFrame(() => {
      if (typeof bookRec.location === "number" && bookRec.location > 0) goToFraction(bookRec.location);
      else update();
    });

    const goTxtChapter = (dir) => {
      if (!toc.length) {
        scroller.scrollBy({ top: dir * scroller.clientHeight * 0.85, behavior: "smooth" });
        return;
      }
      const refTop = scroller.scrollTop + 72;
      let curIdx = -1;
      for (let i = 0; i < toc.length; i++) {
        if (toc[i].el.offsetTop <= refTop) curIdx = i;
        else break;
      }
      const nextIdx = Math.max(0, Math.min(toc.length - 1, curIdx + dir));
      if (nextIdx !== curIdx || (dir > 0 && curIdx === -1)) {
        toc[nextIdx].el.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };

    return {
      kind: "txt",
      applyStyle,
      prev: () => goTxtChapter(-1),
      next: () => goTxtChapter(1),
      goToFraction,
      destroy: () => { cancelAnimationFrame(raf); },
    };
  }
}

window.__carolineReader = new CarolineReader();
