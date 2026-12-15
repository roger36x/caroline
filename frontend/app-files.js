// caroline 前端:文件应用(界面模型改造第三步)
// 文件查看不再按工作流各占一张全局标签:它们收进「文件」这个应用,应用只有一个页面,
// 同一时刻显示一个工作流的文件树。从别处再点另一个工作流的文件,就在这一个页面里换过去。
//
// 与终端应用(app-terminal.js)同构,差别都源于内容是一张同源页面(frontend/pages/files.html,
// Monaco 编辑器)而不是 xterm:
//   1. 那一页自己按 URL 上的 domain 参数拉目录树,所以换工作流就是换 iframe 的地址;
//   2. 展开的目录、打开的文件由那一页按工作区自己存(cd_files_app_<root>),这里只记「在看哪个」;
//   3. 顶栏是项目目录的标签条(形制与浏览器/终端应用共用 .ps-item):开着哪几个目录、
//      当前在看哪个。每个目录自己的文件标签与展开态由那一页按 root 存,与这里无关。
const FILES_PAGE_KEY = "files";                 // pages[].url 里的页 key
const FILES_APP_UID = "caroline.files.0001";   // 与应用注册表里那条一致,程序坞按它认运行态
const FILE_BROWSER_PAGE_KEY = "file-browser";    // 只读浏览器:对话里的文件链接统一落到这一页
const FILE_BROWSER_STATE_KEY = "cd_file_browser";
const FILE_OPEN_LAST_APP_KEY = "cd_file_open_last_app";
let filesRoots = [];         // [{id, name}] 顶栏上开着的项目目录,次序即标签次序
let filesCurrent = null;     // {id, name} 当前显示的那个(仍是它,各处调用点不变)
let _filesPicking = false;
let _filesRestoring = false;
let _filesLegacy = [];       // 旧版本存在 cd_pages 里的 files 条目,迁移用
let fileBrowserCurrent = (() => {
  try {
    const x = JSON.parse(localStorage.getItem(FILE_BROWSER_STATE_KEY) || "null");
    if (x && typeof x === "object") return {
      root: String(x.root || "_desktop"),
      path: String(x.path || "").replace(/^\/+/, ""),
      line: String(x.line || ""),
      dir: !!x.dir,
    };
  } catch {}
  return { root: "", path: "", line: "" };
})();

// ---- 极简文件浏览器 ---------------------------------------------------------
// Monaco IDE 是编辑工具；对话里的文件链接首先是阅读动作。把阅读做成单例应用：连续点链接
// 只更新这一页里的目录与预览，不再为每个文件制造一张互不相干的裸页面。
function fileBrowserAppDef() {
  const desk = (typeof desktopApps !== "undefined" ? desktopApps : []) || [];
  const doms = (typeof domains !== "undefined" ? domains : []) || [];
  const hit = desk.find((a) => a.page === FILE_BROWSER_PAGE_KEY);
  if (hit) return hit;
  for (const d of doms) {
    const a = (d.apps || []).find((x) => x.page === FILE_BROWSER_PAGE_KEY);
    if (a) return a;
  }
  return { id: FILE_BROWSER_PAGE_KEY, uid: FILE_BROWSER_PAGE_KEY, label: "文件浏览器", page: FILE_BROWSER_PAGE_KEY };
}
function fileBrowserPage() { return pages.find((x) => x.url === FILE_BROWSER_PAGE_KEY) || null; }
function fileBrowserFrame() {
  const p = fileBrowserPage();
  return p && p.el ? p.el.querySelector(".fbr-frame") : null;
}
function fileBrowserSrc(x) {
  let u = `/workbench/page?id=${encodeURIComponent(FILE_BROWSER_PAGE_KEY)}&root=${encodeURIComponent(x.root || "_desktop")}`;
  if (x.path) u += `&path=${encodeURIComponent(x.path)}`;
  if (x.line) u += `&line=${encodeURIComponent(x.line)}`;
  if (x.dir) u += `&dir=1`;
  return u;
}
function fileBrowserRemember(root, path = "", line = "", dir = false) {
  fileBrowserCurrent = {
    root: String(root || "_desktop"),
    path: String(path || "").replace(/^\/+/, ""),
    line: String(line || ""),
    dir: !!dir,
  };
  try { localStorage.setItem(FILE_BROWSER_STATE_KEY, JSON.stringify(fileBrowserCurrent)); } catch {}
  return fileBrowserCurrent;
}
function _fileBrowserBuild(host) {
  host.classList.add("file-browser-host");
  const head = document.createElement("div");
  head.className = "fbr-head";
  host._headNode = head;
  // 普通 iframe 没有尺寸时会退回浏览器默认的 300×150。这个应用与 Monaco IDE 一样是
  // 满铺型宿主，宽高必须从 overlay-content 一路传到 iframe；写在专属宿主上，避免依赖
  // 全局 style.css 的加载次序，也不影响其他普通 HTML 应用的留白。
  host.style.padding = "0";
  host.style.overflow = "hidden";
  host.innerHTML = '<div class="file-browser-app" style="width:100%;height:100%;min-height:0">'
    + '<iframe class="fbr-frame" title="文件浏览器" style="display:block;width:100%;height:100%;border:0"></iframe></div>';
  const f = host.querySelector(".fbr-frame");
  f.onload = () => {
    // 首次赋 src 时 URL 已带当前文件，再 postMessage 一遍会让 iframe 重复读取文件。
    // 只在加载期间目标又发生变化时补发最新位置。
    try {
      const u = new URL(f.contentWindow.location.href);
      const same = (u.searchParams.get("root") || "_desktop") === (fileBrowserCurrent.root || "_desktop")
        && (u.searchParams.get("path") || "") === (fileBrowserCurrent.path || "")
        && (u.searchParams.get("line") || "") === (fileBrowserCurrent.line || "")
        && (!!u.searchParams.get("dir")) === !!fileBrowserCurrent.dir;
      if (!same) f.contentWindow.postMessage({ type: "file-browser-open", ...fileBrowserCurrent }, "*");
    } catch { try { f.contentWindow.postMessage({ type: "file-browser-open", ...fileBrowserCurrent }, "*"); } catch {} }
  };
}
function fileBrowserEnsurePage(show = false) {
  let p = fileBrowserPage();
  if (!p) {
    const a = fileBrowserAppDef();
    openContentPage(FILE_BROWSER_PAGE_KEY, a.label || "文件浏览器", "F", _fileBrowserBuild, false,
                    { app: true, appid: a.uid || a.id });
    p = fileBrowserPage();
  }
  if (show && p) showOverlay(p);
  return p;
}
function openFileBrowser(root, path = "", line = "", show = true, dir = false) {
  // 手机与桌面共用完整文件页；目录、返回入口和最近文件状态保持一致。
  const p = fileBrowserEnsurePage(false);
  if (!p) return null;
  fileBrowserRemember(root, path, line, dir);
  const f = fileBrowserFrame();
  if (f) {
    if (!f.getAttribute("src")) f.setAttribute("src", fileBrowserSrc(fileBrowserCurrent));
    else {
      try { f.contentWindow.postMessage({ type: "file-browser-open", ...fileBrowserCurrent }, "*"); }
      catch { f.setAttribute("src", fileBrowserSrc(fileBrowserCurrent)); }
    }
  }
  if (show) showOverlay(p);
  return p;
}
function openFileBrowserApp(show = true, domainId = "") {
  // 从程序坞重新打开或整页刷新时，应用应回到最后阅读的文件。这里不能再用空 path
  // 覆盖已经持久化的状态；真正从对话打开新文件仍走 openFileBrowser，正常替换它。
  if (fileBrowserCurrent.path) {
    return openFileBrowser(fileBrowserCurrent.root, fileBrowserCurrent.path, fileBrowserCurrent.line, show, fileBrowserCurrent.dir);
  }
  const root = domainId && domainId !== "_desktop"
    ? domainId : ((typeof curDomainId === "string" && curDomainId) || "_desktop");
  return openFileBrowser(root, "", "", show);
}

// 工具栏移入宿主后，预览 iframe 内外都能收起文件操作和完整路径。
function fileBrowserDismissControls(ev) {
  const head = fileBrowserPage()?.el?._headNode;
  if (!head) return;
  const menu = head.querySelector("#open-with.menu-open");
  const crumb = head.querySelector('#crumb[aria-expanded="true"]');
  const escape = ev.key === "Escape";
  const dismissMenu = menu && (escape || !menu.contains(ev.target));
  const dismissPath = crumb && (escape || !crumb.closest("#fbr-path").contains(ev.target));
  const visible = escape && ((dismissMenu && menu.getClientRects().length) || (dismissPath && crumb.getClientRects().length));
  if (dismissMenu) menu.dispatchEvent(new Event("file-browser-dismiss-menu"));
  if (dismissPath) crumb.dispatchEvent(new Event("file-browser-dismiss-path"));
  if (visible) {
    ev.preventDefault();
    ev.stopPropagation();
    if (dismissMenu) menu.querySelector("#open-app-menu")?.focus();
  }
}
document.addEventListener("click", fileBrowserDismissControls, true);
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") fileBrowserDismissControls(ev); }, true);

function filesPage() { return pages.find((x) => x.url === FILES_PAGE_KEY) || null; }
function filesFrameEl() { const p = filesPage(); return p && p.el ? p.el.querySelector(".fa-frame") : null; }
function filesPageSrc(id) { return `/workbench/page?id=files&domain=${encodeURIComponent(id)}`; }
function filesCanLeave() {
  const f = filesFrameEl();
  if (!f) return true;
  let state;
  try {
    state = f.contentWindow?.deskIdeLeaveState?.()
      || { dirty: !!f.contentDocument?.querySelector(".tab.dirty") };
  } catch { return true; } // 发行 IDE 同源；第三方定制 iframe 不读其文档。
  if (state.saving) { alert(DeskI18n.t("ide.waitForSave")); return false; }
  return !state.dirty || confirm(DeskI18n.t("ide.discardBeforeLeaving"));
}
// 应用注册表里那条文件应用的 uid:程序坞按 appid 认运行态,取不到就用内置默认值
function filesAppUid() {
  let uid = FILES_APP_UID;
  const desk = (typeof desktopApps !== "undefined" ? desktopApps : []) || [];
  const doms = (typeof domains !== "undefined" ? domains : []) || [];
  for (const d of doms) for (const a of d.apps || []) if (a.page === "files") uid = a.uid || a.id || uid;
  for (const a of desk) if (a.page === "files") uid = a.uid || a.id || uid;
  return uid;
}
// 工作流名以工作流列表为准(改过名的情况);列表里没有这条(会话 cwd 那路的 abs: 目录)就用调用方给的
function _filesName(id, fallback) {
  const d = (typeof domains !== "undefined" ? domains : []).find((x) => x.id === id);
  return (d && d.name) || fallback || id;
}

// ---- 应用页宿主 ----
function filesEnsurePage(show = false) {
  let p = filesPage();
  if (!p) {
    // 先建后显:showOverlay 要读 p.files 才知道该把页面装载进来
    openContentPage(FILES_PAGE_KEY, "文件", "F", _filesBuild, false, { app: true, appid: filesAppUid() });
    p = filesPage();
    if (p) p.files = true;
  }
  if (show && p) showOverlay(p);
  return p;
}
// 程序坞与“最近应用”打开的是文件应用本身：有上次目录就原样回来，没有才落到当前工作流
//（全局态则是 Caroline 根目录）。不能再直接开一张裸 files.html，否则会绕过应用内部的目录标签。
function openFilesApp(show = true, domainId = "") {
  const p = filesEnsurePage(false);
  if (!p) return null;
  if (!filesCurrent) {
    const id = domainId && domainId !== "_desktop"
      ? domainId
      : ((typeof curDomainId === "string" && curDomainId) || "_desktop");
    return openFilesPage({ id, name: _filesName(id, id === "_desktop" ? "Caroline" : id) }, show);
  }
  if (show) showOverlay(p);
  else if (typeof appPageVisible === "function" && appPageVisible(p)) filesShown();
  return p;
}
function _filesBuild(host) {
  host.classList.add("files-host");
  // 顶栏经 _headNode 插槽住进 overlay 页头(#overlay-title 的位置),右侧沿用页头自带的
  // 收起/关闭。标签条的形制与浏览器、终端两个应用共用(.ps-item 那一套),不另画一种。
  const head = document.createElement("span");
  head.className = "fa-head";
  head.innerHTML = '<span class="fa-tabs"></span>';
  host._headNode = head;
  host.innerHTML = '<div class="files-app"><iframe class="fa-frame" title="文件"></iframe></div>';
  head.addEventListener("keydown", filesFolderShortcut());
  const f = host.querySelector(".fa-frame");
  f.addEventListener("load", () => {
    // 键盘事件不会从 iframe 冒泡到宿主，直接在同源编辑器文档上绑定。
    try { f.contentDocument?.addEventListener("keydown", filesFolderShortcut(), true); } catch {}
  });
  filesRenderHead();
}
// 各处入口(工作流面板的文件夹钮、右键菜单、会话 cwd、刷新后的恢复)都走这一个函数,签名不变。
// 已经开着别的工作流:同一个页面换过去,不再多开一页。
function openFilesPage(project, show = true) {
  const id = String((project && project.id) || "");
  if (!id) return null;
  if (filesCurrent && filesCurrent.id !== id && !filesCanLeave()) return null;
  const p = filesEnsurePage(false);
  if (!p) return null;
  const row = { id, name: _filesName(id, project && project.name) };
  // 已经开着就切过去,不重复加一条(同一个目录从会话、面板、右键三处都进得来)
  const at = filesRoots.findIndex((x) => x.id === id);
  if (at < 0) filesRoots.push(row); else filesRoots[at] = row;
  filesCurrent = row;
  filesRenderHead();
  persistFilesPage();
  if (show) showOverlay(p);   // 真正装载那一页是在 filesShown(应用显示出来那一刻)
  else if (typeof appPageVisible === "function" && appPageVisible(p)) filesShown();
  return p;
}
// 交给编辑器打开某个文件。root 与 openFilesPage 的 id 同一套(域 id 或 abs:<绝对目录>),
// rel 是相对该 root 的路径。
//
// iframe 启动时按 `cd_files_app_<domain>` 恢复文件标签。先检查离开是否安全，再写恢复态。
// 行号暂不交接：恢复态只保存文件路径。
function openFileInIde(root, rel) {
  const id = String(root || ""), path = String(rel || "").replace(/^\/+/, "");
  if (!id || !path) return null;
  const same = filesCurrent && filesCurrent.id === id;
  if (same && !filesCanLeave()) return null;
  const key = "cd_files_app_" + id;
  const p = openFilesPage({ id, name: id.startsWith("abs:") ? id.slice(4).split("/").pop() : id }, false);
  if (!p) return null;
  let st = {};
  try { st = JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch {}
  const tabs = (Array.isArray(st.tabs) ? st.tabs : []).filter((x) => x && x !== path);
  tabs.push(path);
  st.tabs = tabs.slice(-12);      // 别把它的标签条撑满:每交接一次就多一个
  st.last = path;
  // 展开到这个文件所在的那一层,否则树是收着的,人还得自己点开一路
  const dirs = new Set(Array.isArray(st.expanded) ? st.expanded : []);
  const segs = path.split("/");
  for (let i = 1; i < segs.length; i++) dirs.add(segs.slice(0, i).join("/"));
  st.expanded = [...dirs];
  try { localStorage.setItem(key, JSON.stringify(st)); } catch {}
  // 已装载相同的根时，才重读恢复态。首次打开直接由 showOverlay 装载。
  const f = filesFrameEl();
  if (same && f?.getAttribute("src") === filesPageSrc(id)) {
    try { f.contentWindow?.location.replace(filesPageSrc(id)); } catch {}
  }
  showOverlay(p);
  return p;
}

// 「用其他应用打开」只认注册表里的显式能力声明。应用出现在程序坞不等于能接文件；
// file_open.accept 用扩展名或 * 声明范围，handler 则落到 Caroline 已知、可校验的入口。
// iframe 只拿到展示所需的字段，真正执行时还会再查一次注册表，不能借消息调用任意函数。
function fileOpenCandidates(path) {
  const ext = String(path || "").split(".").pop().toLowerCase();
  const rows = [];
  const seen = new Set();
  const push = (a) => {
    const cap = a && a.file_open;
    const accept = cap && Array.isArray(cap.accept) ? cap.accept.map((x) => String(x).toLowerCase().replace(/^\./, "")) : [];
    const key = String((a && (a.uid || a.id)) || "");
    if (!key || seen.has(key) || !cap || !["ide", "browser", "reader"].includes(cap.handler)
        || (!accept.includes("*") && !accept.includes(ext))) return;
    seen.add(key);
    rows.push({ key, label: a.label || a.id || "应用", icon: a.icon || "", handler: cap.handler || "" });
  };
  for (const a of ((typeof desktopApps !== "undefined" ? desktopApps : []) || [])) push(a);
  for (const d of ((typeof domains !== "undefined" ? domains : []) || [])) for (const a of (d.apps || [])) push(a);
  return rows;
}

function openFileInApp(key, root, rel) {
  const app = fileOpenCandidates(rel).find((x) => x.key === String(key || ""));
  if (!app) return null;
  let opened = null;
  if (app.handler === "ide") opened = openFileInIde(root, rel);
  else if (app.handler === "browser" && typeof browserOpenTab === "function") {
    const path = String(rel || "").replace(/^\/+/, "");
    const url = `/workbench/view?root=${encodeURIComponent(root || "_desktop")}&path=${encodeURIComponent(path)}`;
    opened = browserOpenTab(url, path.split("/").pop() || path, {}, true);
  } else if (app.handler === "reader") {
    opened = openFileInReader(root, rel);
  }
  if (opened) {
    try { localStorage.setItem(FILE_OPEN_LAST_APP_KEY, app.key); } catch {}
  }
  return opened;
}

function openFileInReader(root, rel) {
  const path = String(rel || "").replace(/^\/+/, rel && String(rel).startsWith("/") ? "/" : "");
  const name = path.split("/").pop() || "阅读器";
  const desk = (typeof desktopApps !== "undefined" ? desktopApps : []) || [];
  const meta = desk.find((a) => a && a.page === "reader");
  const appid = (meta && (meta.uid || meta.id)) || "caroline.reader.9c4a12";
  const r = !path.startsWith("/") && root ? root : "";
  const params = new URLSearchParams({ path });
  if (r) params.set("root", r);
  const url = `/pages/reader.html?${params.toString()}`;
  const existing = (typeof pages !== "undefined" ? pages : []).find((p) => p && p.appid === appid);
  const preferSide = !!(typeof pActive !== "undefined" && pActive && String(pActive.url || "").startsWith("chat:")
    && typeof showAppSide === "function");
  if (existing && existing.el) {
    const iframe = existing.el.querySelector("iframe");
    if (iframe && iframe.contentWindow) {
      try {
        iframe.contentWindow.postMessage({ type: "caroline-reader-open", root: r, path, name }, location.origin);
      } catch {}
    }
    if (preferSide) showAppSide(existing);
    else showOverlay(existing);
    return existing;
  }
  const opened = openPage(url, "阅读器", { app: true, appid }, !preferSide);
  if (preferSide && opened) showAppSide(opened);
  return opened;
}

// 应用被显示出来(showOverlay 末尾调):这时才把 iframe 指到当前工作流。
// 隐藏时不装载:Monaco 那一页不轻,而刷新之后未必会打开它。
function filesShown() {
  const f = filesFrameEl();
  if (!f || !filesCurrent) return;
  const want = filesPageSrc(filesCurrent.id);
  if ((f.getAttribute("src") || "") !== want) f.setAttribute("src", want);
  filesRenderHead();
}
function filesRenderHead() {
  const p = filesPage();
  if (!p || !p.el || !p.el._headNode) return;
  const strip = p.el._headNode.querySelector(".fa-tabs");
  if (!strip) return;
  strip.innerHTML = "";
  for (const r of filesRoots) {
    const d = document.createElement("div");
    d.className = "ps-item fa-tab" + (filesCurrent && r.id === filesCurrent.id ? " active" : "");
    d.dataset.id = r.id;
    d.title = r.name;
    d.innerHTML = '<span class="ps-ic"><img src="/icon-folder.png" alt=""></span>'
      + `<span class="ps-title">${escapeHtml(r.name)}</span>`
      + `<span class="ps-x" aria-label="关闭">${ICONS.close}</span>`;
    d.onclick = () => filesActivateRoot(r.id);
    d.querySelector(".ps-x").onclick = (ev) => { ev.stopPropagation(); filesCloseRoot(r.id); };
    strip.appendChild(d);
  }
  psTabsBindDrag(strip, (ids) => {
    filesRoots.sort((a, b) => ids.indexOf(a.id) - ids.indexOf(b.id));
    filesRenderHead(); persistFilesPage();
  });
  const add = document.createElement("button");
  add.className = "fa-new"; add.type = "button"; add.setAttribute("aria-label", DeskI18n.t("ide.openFolder"));
  add.setAttribute("aria-label", add.title);
  add.innerHTML = ICONS.plus || "+";
  add.onclick = (ev) => { ev.stopPropagation(); filesPickRoot(ev.currentTarget); };
  strip.appendChild(add);
  p.title = filesCurrent ? filesCurrent.name : "文件";
}

// 切到另一个已开着的目录。一个 iframe 换地址,不为每个目录各留一份 Monaco:
// 那一页启动时会按 cd_files_app_<root> 把上次的文件标签与展开态恢复回来,所以切回去看到的
// 还是原样。代价是切换要重走一次启动(资源已在缓存里,通常不到一秒),换来的是不管开几个
// 目录都只有一份编辑器实例——聊天页那次卡死就是几十份重活页面攒出来的。
function filesActivateRoot(id) {
  const row = filesRoots.find((x) => x.id === id);
  if (!row || (filesCurrent && filesCurrent.id === id) || !filesCanLeave()) return;
  filesCurrent = row;
  filesRenderHead();
  persistFilesPage();
  filesShown();
}

// 关掉一个目录标签。关的是当前那个就落到邻座上;一个都不剩时整页收掉——
// 空着的文件应用没有可看的东西,留一张空页比关掉更难理解。
function filesCloseRoot(id) {
  const at = filesRoots.findIndex((x) => x.id === id);
  if (at < 0) return;
  if (filesRoots.length === 1) {
    const p = filesPage();
    if (p && typeof closePage === "function") closePage(p);
    else filesPageClosed();
    return;
  }
  const active = filesCurrent?.id === id;
  if (active && !filesCanLeave()) return;
  filesRoots.splice(at, 1);
  if (active) {
    filesCurrent = filesRoots[Math.min(at, filesRoots.length - 1)];
    filesRenderHead();
    persistFilesPage();
    filesShown();
    return;
  }
  filesRenderHead();
  persistFilesPage();
}

// 「+」支持直接打开目录，另保留已有工作流及已登记代码仓的快捷入口。
function filesRootCandidates() {
  const out = [];
  const seen = new Set(filesRoots.map((x) => x.id));
  for (const d of (typeof domains !== "undefined" ? domains : []) || []) {
    if (d.id && !seen.has(d.id)) { seen.add(d.id); out.push({ id: d.id, name: d.name || d.id }); }
    for (const r of d.repos || []) {
      const id = r.path ? "abs:" + r.path : "";
      if (!id || seen.has(id)) continue;
      seen.add(id);
      out.push({ id, name: r.path.replace(/\/+$/, "").split("/").pop() || r.path });
    }
  }
  return out;
}
function filesIsMac() { return /Mac/.test(navigator.platform || ""); }

function filesFolderShortcut() {
  let chordUntil = 0;
  return (ev) => {
    if (ev.isComposing || ev.repeat || ["Control", "Meta", "Shift", "Alt"].includes(ev.key)) return;
    const pending = Date.now() < chordUntil;
    chordUntil = 0;
    const mac = filesIsMac();
    if (ev.shiftKey || ev.altKey || (mac ? !ev.metaKey || ev.ctrlKey : !ev.ctrlKey || ev.metaKey)) return;
    const key = ev.key.toLowerCase();
    if (!(key === "o" && (mac || pending)) && !(!mac && key === "k")) return;
    if (!appPageVisible(filesPage())) return;
    ev.preventDefault(); ev.stopPropagation();
    if (key === "k") chordUntil = Date.now() + 2000;
    else filesChooseFolder();
  };
}

function filesFolderPath(chosen) {
  // Windows 选择器返回盘符或 UNC，保留卷根／共享根；Unix 路径不把反斜杠当分隔符。
  const win = /^[A-Za-z]:[\\/]/.test(chosen) || chosen.startsWith("\\\\") || chosen.startsWith("//");
  const input = win ? chosen.replace(/\\/g, "/") : chosen;
  const drive = /^[A-Za-z]:\//.exec(input)?.[0];
  const unc = win && /^\/\/([^/]+)\/([^/]+)(?:\/|$)/.exec(input);
  if (input.startsWith("//") && win && (!unc || [unc[1], unc[2]].some((p) => p === "." || p === ".." || p === "?"))) return null;
  const root = drive || (unc ? `//${unc[1]}/${unc[2]}/` : (input.startsWith("/") ? "/" : ""));
  if (!root) return null;
  const parts = [];
  for (const part of input.slice(root.length).split("/")) {
    if (part === "..") parts.pop();
    else if (part && part !== ".") parts.push(part);
  }
  return { path: root + parts.join("/"), name: parts.at(-1) || (unc ? unc[2] : root) };
}

async function filesChooseFolder() {
  const page = filesPage(), previous = filesCurrent;
  if (_filesPicking || !page) return;
  _filesPicking = true;
  const stillHere = () => filesPage() === page && filesCurrent === previous && appPageVisible(page);
  try {
    const chosen = await pickFolder(DeskI18n.t("ide.folderPathPrompt"));
    if (!chosen || !stillHere()) return;
    const folder = filesFolderPath(chosen);
    if (!folder) { alert(DeskI18n.t("ide.needAbsolutePath")); return; }
    const id = "abs:" + folder.path;
    const data = await api(`/workbench/fs?root=${encodeURIComponent(id)}`);
    if (!Array.isArray(data?.items)) throw new Error("invalid folder listing");
    if (stillHere()) openFilesPage({ id, name: folder.name }, !appPageInSide(page));
  } catch (error) {
    if (stillHere()) alert(DeskI18n.t(error?.status === 404 ? "ide.folderUnavailable" : "ide.folderCheckFailed"));
  } finally { _filesPicking = false; }
}

function filesPickRoot(anchor) {
  const r = anchor.getBoundingClientRect();
  openCtxMenu(r.left, r.bottom + 6, [
    { label: DeskI18n.t("ide.openFolder"), value: filesIsMac() ? "⌘O" : "Ctrl+K Ctrl+O", fn: filesChooseFolder },
    ...filesRootCandidates().map((x, i) => ({ label: x.name, sep: i === 0, fn: () =>
      openFilesPage(x, !appPageInSide(filesPage())) })),
  ], "rp-wide");
}
// 应用页被关掉(页头的 × / 程序坞的关闭):这个应用没有后端资源要收,只把「在看哪个」清掉,
// 下次打开从工作流面板重新指定,不再恢复上一次那个。
function filesPageClosed() {
  filesRoots = [];
  filesCurrent = null;
  try { localStorage.removeItem("cd_files"); } catch {}
}

// ---- 持久化 ----
// 应用页本身不进 cd_pages(persistPages 对 app 页返回 null),当前工作流自己存一份:
// 不存的话刷新之后这一页凭空消失,用户得回工作流面板再点一次。
function persistFilesPage() {
  if (_filesRestoring || (typeof _restoringPages !== "undefined" && _restoringPages)) return;
  if (!filesRoots.length) { try { localStorage.removeItem("cd_files"); } catch {} return; }
  try {
    localStorage.setItem("cd_files", JSON.stringify({
      roots: filesRoots.map((x) => ({ id: x.id, name: x.name })),
      cur: filesCurrent ? filesCurrent.id : "",
    }));
  } catch {}
}
// 旧版本把文件页存在 cd_pages 里(kind: "files",每个工作流一条),restorePages 在这里把它们
// 转交过来,迁移只发生一次
function filesAdoptLegacy(items) { _filesLegacy = (items || []).slice(); }
function restoreFilesPage() {
  let d;
  try { d = JSON.parse(localStorage.getItem("cd_files") || "null"); } catch {}
  // 三种存法都认:新的 {roots,cur};上一版的 {id,name}(只有一个目录);
  // 再往前是每个工作流一条的 cd_pages 条目,由 filesAdoptLegacy 转交过来。
  let rows = [];
  let cur = "";
  if (d && Array.isArray(d.roots)) {
    rows = d.roots.filter((x) => x && x.id).map((x) => ({ id: String(x.id), name: x.name || "" }));
    cur = String(d.cur || "");
  } else if (d && d.id) {
    rows = [{ id: String(d.id), name: d.name || "" }];
  }
  if (!rows.length) {
    rows = _filesLegacy.filter((x) => x && x.id).map((x) => ({ id: String(x.id), name: x.name || "" }));
  }
  _filesLegacy = [];
  if (!rows.length) return;
  _filesRestoring = true;
  for (const r of rows) openFilesPage(r, false);
  const hit = rows.find((x) => x.id === cur);
  if (hit) { filesCurrent = filesRoots.find((x) => x.id === hit.id) || filesCurrent; filesRenderHead(); }
  _filesRestoring = false;
  persistFilesPage();
}
