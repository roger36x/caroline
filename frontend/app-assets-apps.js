// 由 app-assets.js 分拆(2026-08-27,纯搬移;specs/2026-08-27-repo-partition-2.md),第 5/6 片
function curDomainId() { return nav.type === "domain" ? nav.id : DESKTOP; }   // 终端归属的工作区
function _welcomeEngine(wantShepherd = typeof shepherdMode !== "undefined" && !!shepherdMode) {
  const e = typeof engineInfo !== "undefined" ? engineInfo : null;
  const auth = typeof engineAuth !== "undefined" ? engineAuth : null;
  const loggedIn = (id) => !!(auth && auth[id] === true);
  const availList = e && e.engines && e.available
    ? Object.keys(e.engines).filter((id) => e.available[id] && (!wantShepherd || e.manifest?.[id]?.shepherd !== false))
    : [];
  const hasLoggedIn = availList.some(loggedIn);
  if (wantShepherd
      && e && ["claude", "codex", "pi", "antigravity"].includes(e.shepherd_engine)
      && (!e.available || e.available[e.shepherd_engine])
      && (!hasLoggedIn || loggedIn(e.shepherd_engine))) return e.shepherd_engine;
  if (!e || !e.available || (e.available[curEngine] && (!hasLoggedIn || loggedIn(curEngine)))) return curEngine;
  if (hasLoggedIn) {
    const authed = availList.find(loggedIn);
    if (authed) return authed;
  }
  return Object.keys(e.engines || {}).find((id) => e.available[id]
    && (!wantShepherd || e.manifest?.[id]?.shepherd !== false)) || curEngine;
}
function _welcomeHTML() {
  const e = typeof engineInfo !== "undefined" ? engineInfo : null;
  const baseEngine = _welcomeEngine();
  const meta = e && e.engines && e.engines[baseEngine];
  const shepherdOn = typeof shepherdMode !== "undefined" && !!shepherdMode;
  const label = shepherdOn ? "Shepherd" : ((meta && meta.label) || baseEngine || DeskI18n.t("engines.fallback"));
  const available = !e || !e.available || !!e.available[baseEngine];   // Shepherd 也经当前引擎执行
  const attachIcon = HS_ICONS.clip;   // 与会话输入区共用字形、16px 尺寸及描边。
  const sendIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M6.5 10.5 12 5l5.5 5.5"/></svg>';
  const alertIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 3.8 19h16.4zM12 9v4M12 16h.01"/></svg>';
  const engineRows = e && e.engines ? Object.entries(e.engines)
    .filter(([id]) => !e.available || !!e.available[id])
    .map(([id, item]) => {
      const on = !shepherdOn && id === baseEngine;
      return `<button class="frw-engine-item${on ? " selected" : ""}" type="button" data-engine="${escapeHtml(id)}" role="option" aria-selected="${on ? "true" : "false"}"><span class="frw-engine-icon">${BRAND_ICONS[id] || ICONS[ENGINE_ICON[id]] || ""}</span><span>${escapeHtml(item.label || id)}</span><span class="frw-engine-check">${on ? RP_CHECK : ""}</span></button>`;
    }).join("") : "";
  // Shepherd 是联合引擎，不在 engines 表里；与侧栏引擎菜单一样单列在分隔线之后。
  const shepherdRow = engineRows
    ? `<div class="frw-engine-sep" role="separator"></div><button class="frw-engine-item${shepherdOn ? " selected" : ""}" type="button" data-engine="" data-shepherd="1" role="option" aria-selected="${shepherdOn ? "true" : "false"}"><span class="frw-engine-icon">${BRAND_ICONS.shepherd}</span><span>Shepherd</span><span class="frw-engine-check">${shepherdOn ? RP_CHECK : ""}</span></button>`
    : "";
  return `<div class="vibe-empty welcome-empty frw-welcome" data-engine-ready="${available ? "1" : "0"}">
    <div class="frw-frame">
      <h1 class="frw-title"><span>今天想让 Caroline 做什么？</span></h1>
      ${available ? "" : `<div class="frw-notice">${alertIcon}<span>${escapeHtml(label)} 尚未完成配置，发送前请先检查设置。</span><button type="button">去设置</button></div>`}
      <div class="frw-composer">
        <textarea class="frw-input" rows="1" maxlength="20000" placeholder="写点什么..." aria-label="描述你想完成的事情"></textarea>
        <div class="frw-composer-row">
          <div class="frw-tools"><button class="frw-attach" type="button" aria-label="添加文件夹">${attachIcon}</button><label class="frw-destination"><select class="frw-domain" aria-label="选择聊天或助理"><option value="">聊天</option>${(domains || []).filter((d) => d && d.id && d.id !== DESKTOP && !d.kind).map((d) => `<option value="${escapeHtml(d.id)}">${escapeHtml(d.name || d.id)}</option>`).join("")}</select></label><button class="frw-context" type="button" aria-label="移除文件夹" hidden></button></div>
          <button class="frw-engine" type="button" aria-label="选择引擎，当前为 ${escapeHtml(label)}" aria-haspopup="listbox" aria-expanded="false"><span class="frw-engine-icon">${shepherdOn ? BRAND_ICONS.shepherd : (BRAND_ICONS[baseEngine] || ICONS[ENGINE_ICON[baseEngine]] || "")}</span><span class="frw-engine-label">${escapeHtml(label)}</span></button>
          <button class="frw-send" type="button" aria-label="发送">${sendIcon}</button>
        </div>
        <div class="frw-engine-menu" role="listbox" aria-label="选择引擎" hidden>${engineRows ? engineRows + shepherdRow : '<div class="frw-picker-empty">还没有可用引擎</div>'}</div>
      </div>
      <div class="frw-error" role="alert" aria-live="polite"></div>
    </div>
  </div>`;
}

// Fixed welcome text; the template keeps Chinese so the page renders before binding.
function _welcomeI18n(root) {
  const bind = (selector, key, params = {}, attr = "text", zh) =>
    DeskI18n.bind(root.querySelector(selector), key, params, attr, zh);
  const engine = root.querySelector(".frw-engine-label")?.textContent || "";
  bind(".frw-title span", "welcome.title");
  bind(".frw-notice > span", "welcome.notConfigured", { engine });
  bind(".frw-notice button", "welcome.openSettings");
  bind(".frw-input", "composer.placeholder", {}, "placeholder", "写点什么...");
  bind(".frw-input", "welcome.inputLabel", {}, "aria-label");
  bind(".frw-attach", "welcome.addFolder", {}, "aria-label");
  bind(".frw-domain", "welcome.destination", {}, "aria-label");
  bind('.frw-domain option[value=""]', "nav.chat");
  bind(".frw-context", "welcome.removeFolder", {}, "aria-label");
  bind(".frw-engine", "welcome.engineCurrent", { name: engine }, "aria-label");
  bind(".frw-send", "composer.send", {}, "aria-label");
  bind(".frw-engine-menu", "welcome.chooseEngine", {}, "aria-label");
  bind(".frw-picker-empty", "welcome.noEngines");
}

function vibeWorkingHTML() {
  // 主区没有打开内容时只提供一条真实入口；首次配置继续由独立设置向导负责。
  return _welcomeHTML();
}

function _wireWelcome(host) {
  const root = host.querySelector(".frw-welcome");
  if (!root) return;
  const input = root.querySelector(".frw-input");
  const send = root.querySelector(".frw-send");
  const error = root.querySelector(".frw-error");
  const destination = root.querySelector(".frw-domain");
  const engineButton = root.querySelector(".frw-engine");
  const engineMenu = root.querySelector(".frw-engine-menu");

  const context = root.querySelector(".frw-context");
  _welcomeI18n(root);
  const state = { path: "", domain: "", engine: _welcomeEngine(),
                  shepherd: typeof shepherdMode !== "undefined" && !!shepherdMode, busy: false };
  root.dataset.engine = state.engine;
  const baseName = (path) => String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || DeskI18n.t("welcome.myProject");
  const resize = () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 200) + "px";
  };
  const engineReady = () => !engineInfo || !engineInfo.available || !!engineInfo.available[state.engine];
  const sync = () => {
    const ready = !!input.value.trim() && !state.busy && engineReady();
    send.classList.toggle("ready", ready);
    send.disabled = state.busy || !engineReady();
    destination.disabled = state.busy;
    engineButton.disabled = state.busy;
    root.querySelector(".frw-attach").disabled = state.busy;
    context.disabled = state.busy;
    context.hidden = !state.path;
    if (state.path) {
      context.innerHTML = `${ICONS.folder}<span></span><b aria-hidden="true">×</b>`;
      context.querySelector("span").textContent = baseName(state.path);
      DeskI18n.bind(context, "welcome.removeFolderPath", { path: state.path }, "title");
    }
  };
  const closeEngineMenu = () => {
    engineMenu.hidden = true;
    engineButton.setAttribute("aria-expanded", "false");
  };
  const chooseFolder = async () => {
    closeEngineMenu();
    if (state.busy) return;
    if (!state.domain) { error.textContent = DeskI18n.t("welcome.needDomain"); destination.focus(); return; }
    const domain = state.domain;
    const path = await pickFolder();
    if (!path || !root.isConnected || state.busy || state.domain !== domain) return;
    state.path = path; error.textContent = ""; sync(); input.focus();
  };
  const linkFolder = async (domain) => {
    const r = await api(`/workbench/domains/${encodeURIComponent(domain)}/repos`, {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ op: "add", path: state.path }), timeout: 60000 });
    if (!(r && r.ok)) throw new Error(DeskI18n.t("welcome.linkFailed", { error: (r && r.error) || DeskI18n.t("welcome.unknownError") }));
  };
  const submit = async () => {
    const text = input.value.trim();
    if (!text) {
      error.textContent = DeskI18n.t("welcome.needText");
      root.querySelector(".frw-composer").classList.remove("invalid");
      requestAnimationFrame(() => root.querySelector(".frw-composer")?.classList.add("invalid"));
      input.focus(); return;
    }
    if (state.busy) return;
    if (!engineReady()) { error.textContent = DeskI18n.t("welcome.needEngine"); sync(); return; }
    state.busy = true; error.textContent = ""; closeEngineMenu(); sync();
    try {
      const domain = state.domain || DESKTOP;
      if (state.path && state.domain) await linkFolder(domain);
      const session = await newHtmlSessionWithPrompt({ domain, engine: state.engine, shepherd_mode: state.shepherd }, text);
      if (!session) throw new Error(DeskI18n.t("welcome.notCreated"));
    } catch (e) {
      error.textContent = e && e.message ? e.message : DeskI18n.t("welcome.createFailed");
      state.busy = false; sync(); input.focus();
    }
  };
  input.oninput = () => { error.textContent = ""; root.querySelector(".frw-composer").classList.remove("invalid"); resize(); sync(); };
  input.onkeydown = (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); submit(); }
  };
  send.onclick = submit;
  root.querySelector(".frw-attach").onclick = chooseFolder;
  destination.onchange = () => {
    closeEngineMenu();
    state.domain = destination.value;
    state.path = "";
    error.textContent = ""; sync(); input.focus();
  };
  context.onclick = () => { state.path = ""; sync(); input.focus(); };
  engineButton.onclick = () => {
    engineMenu.hidden = !engineMenu.hidden;
    engineButton.setAttribute("aria-expanded", engineMenu.hidden ? "false" : "true");
  };
  engineMenu.querySelectorAll("[data-engine]").forEach((row) => {
    row.onclick = () => {
      if (state.busy) return;
      state.shepherd = row.dataset.shepherd === "1";
      state.engine = row.dataset.engine || state.engine || _welcomeEngine();
      if (state.shepherd) state.engine = _welcomeEngine(true);
      root.dataset.userPicked = "1";
      root.dataset.engine = state.engine;
      const meta = engineInfo && engineInfo.engines && engineInfo.engines[state.engine];
      engineButton.querySelector(".frw-engine-icon").innerHTML = state.shepherd
        ? BRAND_ICONS.shepherd : (BRAND_ICONS[state.engine] || ICONS[ENGINE_ICON[state.engine]] || "");
      const selectedLabel = state.shepherd ? "Shepherd" : ((meta && meta.label) || state.engine);
      engineButton.querySelector(".frw-engine-label").textContent = selectedLabel;
      DeskI18n.bind(engineButton, "welcome.engineCurrent", { name: selectedLabel }, "aria-label");
      const notice0 = root.querySelector(".frw-notice > span");
      if (notice0) DeskI18n.bind(notice0, "welcome.notConfigured", { engine: selectedLabel });
      const notice = root.querySelector(".frw-notice");
      if (notice) notice.hidden = !engineInfo || !engineInfo.available || !!engineInfo.available[state.engine];
      engineMenu.querySelectorAll("[data-engine]").forEach((item) => {
        const selected = item === row;
        item.classList.toggle("selected", selected);
        item.setAttribute("aria-selected", selected ? "true" : "false");
        item.querySelector(".frw-engine-check").innerHTML = selected ? RP_CHECK : "";
      });
      closeEngineMenu(); error.textContent = ""; sync(); input.focus();
    };
  });
  root.onkeydown = (event) => {
    if (event.key === "Escape" && !engineMenu.hidden) { event.preventDefault(); closeEngineMenu(); engineButton.focus(); }
  };
  const settings = root.querySelector(".frw-notice button");
  if (settings) settings.onclick = () => openSettings();
  resize(); sync(); setTimeout(() => { if (root.isConnected) input.focus(); }, 0);
}
function clearTerminalView() {   // 主区无终端可显示:隐藏所有 pane + 显示水印,但不销毁(保活,切回来直接显示)
  activeTermId = null; _term = null; _termWs = null; _termRo = null;
  try { localStorage.removeItem("cd_term"); } catch {}
  _showWatermark();
  // term-on 的语义是「终端在场」,手机端的附加键栏(Esc/Tab/方向键)只认它。showView 按视图模式
  // 打这个标,而空态是终端视图却没有终端——手机上就会在起始页底部凭空多出一条键栏。清空即摘标。
  document.body.classList.remove("term-on");
}

// 终端拖入文件:Tauri 拦截 OS 拖放(DOM drop 拿不到文件路径),走 Tauri 事件拿 paths。
// 落点在终端区且有活动会话时,把文件全路径(含特殊字符则 shell 引号)当作键入发给 PTY,尾随空格。
// 对齐系统终端(Terminal.app/iTerm)拖文件即贴路径的行为。
function _shellQuotePath(p) {
  if (/^[\w@%+=:,.\/-]+$/.test(p)) return p;
  return "'" + String(p).replace(/'/g, "'\\''") + "'";
}
function _dropLogicalPoints(position) {
  if (!position || typeof position.x !== "number" || typeof position.y !== "number") return [];
  const dpr = window.devicePixelRatio || 1;
  return dpr !== 1
    ? [[position.x / dpr, position.y / dpr], [position.x, position.y]]
    : [[position.x, position.y]];
}
function _visibleReaderIframeAt(position) {
  const iframes = [...document.querySelectorAll("iframe")].filter((f) => {
    const src = f.getAttribute("src") || f.src || "";
    return /\/pages\/reader\.html(\?|$)/.test(src) && f.offsetWidth > 0 && f.offsetHeight > 0;
  });
  if (!iframes.length) return null;
  for (const [cx, cy] of _dropLogicalPoints(position)) {
    for (const f of iframes) {
      const r = f.getBoundingClientRect();
      if (cx >= r.left && cx <= r.right && cy >= r.top && cy <= r.bottom) return f;
    }
  }
  return (!activeTermId && iframes.length === 1) ? iframes[0] : null;
}
function _notifyReaderDrag(active, position) {
  const iframes = [...document.querySelectorAll("iframe")].filter((f) => {
    const src = f.getAttribute("src") || f.src || "";
    return /\/pages\/reader\.html(\?|$)/.test(src) && f.offsetWidth > 0 && f.offsetHeight > 0;
  });
  if (!iframes.length) return;
  const hit = active ? _visibleReaderIframeAt(position) : null;
  for (const f of iframes) {
    try {
      f.contentWindow?.postMessage({ type: "caroline-reader-drag", active: !!(active && f === hit) }, location.origin);
    } catch {}
  }
}
function _handleFileDrop(paths, position) {
  _notifyReaderDrag(false);
  if (!paths || !paths.length) return;
  const readerFrame = _visibleReaderIframeAt(position);
  if (readerFrame) {
    try {
      readerFrame.contentWindow?.postMessage({ type: "caroline-reader-drop-paths", paths }, location.origin);
    } catch {}
    return;
  }
  if (!activeTermId) return;
  const host = document.getElementById("term-host");
  if (!host || host.offsetWidth === 0) return;
  const pts = _dropLogicalPoints(position);
  const inside = pts.some(([x, y]) => {
    const el = document.elementFromPoint(x, y);
    return !!(el && host.contains(el));
  });
  if (!inside) return;
  const pane = _termPanes[activeTermId];
  if (!pane || !pane.ws || pane.ws.readyState !== 1) return;
  const text = paths.map(_shellQuotePath).join(" ") + " ";
  try { pane.ws.send((pane.enc || new TextEncoder()).encode(text)); pane.term.focus(); } catch {}
}
(function wireTermFileDrop() {
  const T = window.__TAURI__;
  if (!T) { console.warn("[desk] __TAURI__ unavailable, file-drop disabled"); return; }
  // 优先 event.listen:走通用事件总线,core:default 通常已覆盖
  if (T.event && T.event.listen) {
    T.event.listen("tauri://drag-drop", (ev) => {
      const p = ev && ev.payload;
      _handleFileDrop(p && p.paths, p && p.position);
    }).then(() => console.info("[desk] file-drop: listening via event.listen"))
      .catch((e) => console.warn("[desk] event.listen drag-drop failed:", e));
    T.event.listen("tauri://drag-enter", (ev) => {
      const p = ev && ev.payload;
      _notifyReaderDrag(true, p && p.position);
    }).catch(() => {});
    T.event.listen("tauri://drag-over", (ev) => {
      const p = ev && ev.payload;
      _notifyReaderDrag(true, p && p.position);
    }).catch(() => {});
    T.event.listen("tauri://drag-leave", () => {
      _notifyReaderDrag(false);
    }).catch(() => {});
    return;
  }
  // 回退:webview.onDragDropEvent(需 core:webview 权限)
  if (T.webview && T.webview.getCurrentWebview) {
    try {
      const wv = T.webview.getCurrentWebview();
      if (wv && wv.onDragDropEvent) {
        wv.onDragDropEvent((ev) => {
          const p = ev && ev.payload;
          if (!p) return;
          if (p.type === "enter" || p.type === "over") _notifyReaderDrag(true, p.position);
          else if (p.type === "leave") _notifyReaderDrag(false);
          else if (p.type === "drop") _handleFileDrop(p.paths, p.position);
        }).then(() => console.info("[desk] file-drop: listening via onDragDropEvent"))
          .catch((e) => console.warn("[desk] onDragDropEvent failed:", e));
        return;
      }
    } catch (e) { console.warn("[desk] getCurrentWebview failed:", e); }
  }
  console.warn("[desk] no file-drop API found on __TAURI__:", Object.keys(T));
})();
async function newTerminal(engine, domainId) {   // 在指定工作区(默认当前)开一段新会话
  // TUI 退场后只有 GUI 这一条路。函数名留着:任务行、欢迎页、侧栏「+」都在调它,
  // 而它们要的语义没变——「在这个工作区开一段新会话,并把主区切过去」。
  const useShepherd = typeof shepherdMode !== "undefined" && shepherdMode;
  return newHtmlSession({ domain: domainId || curDomainId(),
    engine: useShepherd && (!engine || engine === curEngine) ? hsNewSessionEngine(true) : (engine || curEngine) });
}

// ---- Store:卡片式应用市场,在主区 asset-view 里直接展示 ----
function _appKey(a) { return a.uid || a.id || a.label; }
// 应用是否已有打开的页面(非 agentic):开着的切回去,没开的现开,免得同一个应用被开成两页。
function _appRunningPage(x) {
  return pages.find((pg) => pg.app && pg.appid && pg.appid === (x.a.uid || x.a.id));
}
// 全部应用,按 key 去重。顶栏「最近应用」从这张表里筛。
function _allApps() {
  const all = [], seen = new Set();
  const push = (a, domainId) => {
    if (a.page === "lark-events") return;   // 不恢复已下线应用的旧注册或本机缓存。
    const key = _appKey(a);
    if (seen.has(key)) return;
    seen.add(key);
    all.push({ a, key, domainId });
  };
  // 全局应用(targets=_desktop)先排
  for (const a of desktopApps || []) push(a, DESKTOP);
  for (const d of domains || []) for (const a of d.apps || []) push(a, d.id);
  return all;
}
function openStore(kind, target) {
  // 只剩应用页(官方工作区页已随包安装模型退役:工作流=本地主动创建的文件夹,不从模板/包导入)
  const { body, fresh } = openResourcePage("apps", "应用");
  if (!fresh && body.dataset.target === String(target || "") && body._catalogVersion === _appCatalogVersion()) return;
  body.dataset.target = String(target || "");
  body.className = "md store-host";
  _renderAppsPage(body);
  if (fresh) body.querySelector('.ap-q')?.focus();
}
function _appCatalogVersion() {
  return JSON.stringify([desktopApps, domains.map((d) => [d.id, d.name, d.apps])]);
}
function refreshResourceApps() {
  const body = _resourceBody("apps");
  if (body && _resourceIsOpen("apps")) _renderAppsPage(body);
}
// ---- 应用页：搜索与图标平铺，不带侧栏、标题、分组或「创建」 ----
const _APP_COLORS = ["#d95550", "#4f7fd9", "#8b6cd9", "#46a878", "#d99a3d", "#4a9db8", "#3fa8a0", "#7fae4a", "#c95c7e", "#6f86a8"];
function _appColor(key) {
  let h = 0;
  for (const ch of String(key)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return _APP_COLORS[h % _APP_COLORS.length];
}
// 应用图标:按名称/描述的语义关键词配整块图标瓷贴(SVG 自带渐变底+白色实心图形,参考真应用图标质感);
// 匹配不上才回退"色块+首字"。渐变 id 按类别固定,同类复用同一 defs 无冲突。
// 瓷贴外形:超椭圆(squircle,贝塞尔近似)——直边到圆角曲率连续,贴苹果图标质感;CSS border-radius 是圆弧,做不出
const _AP_SQUIRCLE = "M14 0H34C43.4 0 48 4.6 48 14V34C48 43.4 43.4 48 34 48H14C4.6 48 0 43.4 0 34V14C0 4.6 4.6 0 14 0Z";
function _appTile(gid, c1, c2, glyph) {
  return `<svg viewBox="0 0 48 48"><defs><linearGradient id="apg-${gid}" x1="0" y1="0" x2="0" y2="1">` +
    `<stop offset="0" stop-color="${c1}"/><stop offset="1" stop-color="${c2}"/></linearGradient>` +
    `<clipPath id="apsq"><path d="${_AP_SQUIRCLE}"/></clipPath></defs>` +
    `<g clip-path="url(#apsq)"><rect width="48" height="48" fill="url(#apg-${gid})"/>${glyph}</g>` +
    `<path d="${_AP_SQUIRCLE}" fill="none" stroke="rgba(255,255,255,.22)" stroke-width="1"/></svg>`;
}
// 自带底色与轮廓的整图用这一版:原样画出来,不叠渐变底、不裁圆角、不描高光边——
// 那三样是给「只有一个字形」的图标补外壳的,这里外壳已经在图里,再套一层就是两个圆角
// 相切、边缘露毛刺。k 是整体缩放:各家图标留白宽窄不一,靠它把视觉体量拉齐(见 _APP_TILE_K)。
function _appTilePlain(gid, glyph, k = 1) {
  const g = k === 1 ? glyph
    : `<g transform="translate(12,12) scale(${k}) translate(-12,-12)">${glyph}</g>`;
  return `<svg viewBox="0 0 24 24"${gid === "shell" ? ' class="app-terminal-icon"' : gid === "ide" ? ' class="app-monaco-ide-icon"' : ""}>${g}</svg>`;
}
// 浏览器的圆角底板等大；白色地球放大，不改变应用图标的外框或点击区域。
const BROWSER_ART = '<svg viewBox="1 1 30 30" aria-hidden="true">' +
  '<rect x="1" y="1" width="30" height="30" rx="9" fill="#2d6cdb"/>' +
  '<g fill="none" stroke="#fff" stroke-width="1.6" stroke-linecap="round">' +
  '<circle cx="16" cy="16" r="10.4"/><ellipse cx="16" cy="16" rx="4.6" ry="10.4"/>' +
  '<path d="M6.25 12.4h19.5M6.25 19.6h19.5"/></g></svg>';
// 原创正方形终端图标：应用列表、程序坞与终端标签共用同一份素材。
const TERMINAL_ART = '<image href="/icons/app-terminal-3b65e9edf830.png" width="24" height="24"/>';
// 原创极简代码图标：底板沿用应用超椭圆轮廓，代码符号不变，不叠窗口、外框或阴影。
const MONACO_IDE_ART = '<image href="/icons/app-monaco-ide-original-e1a88b339d2f.png" width="24" height="24"/>';
// 已采纳的 TaskNote V3 与备忘录 V19：保留完整48×48图稿，不另套底板。
const _TASKNOTE_REVIEWED_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><defs><linearGradient id="apg-notepaper" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fbfaf8"/><stop offset="1" stop-color="#f1efe9"/></linearGradient><clipPath id="apsq"><path d="M14 0H34C43.4 0 48 4.6 48 14V34C48 43.4 43.4 48 34 48H14C4.6 48 0 43.4 0 34V14C0 4.6 4.6 0 14 0Z"/></clipPath></defs><g clip-path="url(#apsq)"><rect width="48" height="48" fill="url(#apg-notepaper)"/><g stroke="#c9c5bc" stroke-width="2.6" stroke-linecap="round"><line x1="20" y1="14" x2="38" y2="14"/><line x1="20" y1="24" x2="38" y2="24"/><line x1="20" y1="34" x2="38" y2="34"/></g><g fill="none" stroke="#ef5350" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round"><g transform="translate(12.5 14) scale(.85) translate(-12.5 -14)"><path d="M8.6 14l2.6 2.7 5.1-5.5"/></g><g transform="translate(12.5 24) scale(.85) translate(-12.5 -24)"><path d="M8.6 24l2.6 2.7 5.1-5.5"/></g><g transform="translate(12.5 34) scale(.85) translate(-12.5 -34)"><path d="M8.6 34l2.6 2.7 5.1-5.5"/></g></g></g><path d="M14 0H34C43.4 0 48 4.6 48 14V34C48 43.4 43.4 48 34 48H14C4.6 48 0 43.4 0 34V14C0 4.6 4.6 0 14 0Z" fill="none" stroke="rgba(255,255,255,.22)" stroke-width="1"/></svg>';
const _NOTE_REVIEWED_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" role="img" aria-label="无横线上橙黄下暖白纸色暖浅灰折角备忘录">
<defs>
<linearGradient id="paper" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd166"/><stop offset=".333333" stop-color="#ffd166"/><stop offset=".333333" stop-color="#f8f6f1"/><stop offset="1" stop-color="#e9e6de"/></linearGradient>
<linearGradient id="fold" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#dedad2"/><stop offset="1" stop-color="#cec8bd"/></linearGradient>
</defs>
<path d="M14 0H34C43.4 0 48 4.6 48 14V30Q48 32 46.6 33.4L33.4 46.6Q32 48 30 48H14C4.6 48 0 43.4 0 34V14C0 4.6 4.6 0 14 0Z" fill="url(#paper)"/>
<path d="M30 48Q32 48 32 46V38Q32 32 38 32H46Q48 32 48 30Q48 32 46.6 33.4L33.4 46.6Q32 48 30 48Z" fill="url(#fold)"/>
</svg>`;
const _READER_REVIEWED_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" role="img" aria-label="暖纸朱红书签阅读器"><defs><linearGradient id="apg-rdpaper" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fbfaf7"/><stop offset="1" stop-color="#ece8de"/></linearGradient><linearGradient id="apg-rdrib" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#df5d52"/><stop offset="1" stop-color="#c34038"/></linearGradient><clipPath id="apsq"><path d="M14 0H34C43.4 0 48 4.6 48 14V34C48 43.4 43.4 48 34 48H14C4.6 48 0 43.4 0 34V14C0 4.6 4.6 0 14 0Z"/></clipPath></defs><g clip-path="url(#apsq)"><rect width="48" height="48" fill="url(#apg-rdpaper)"/><rect x="0" y="0" width="8.5" height="48" fill="#e1dbd0"/><line x1="8.5" y1="0" x2="8.5" y2="48" stroke="#cfc8bb" stroke-width="1"/><path d="M27.5 0h9.5v22.5l-4.75-3.6-4.75 3.6V0Z" fill="url(#apg-rdrib)"/><g stroke="#cbc5b9" stroke-width="2.2" stroke-linecap="round"><line x1="15" y1="29.5" x2="36.5" y2="29.5"/><line x1="15" y1="36" x2="31" y2="36"/></g></g><path d="M14 0H34C43.4 0 48 4.6 48 14V34C48 43.4 43.4 48 34 48H14C4.6 48 0 43.4 0 34V14C0 4.6 4.6 0 14 0Z" fill="none" stroke="rgba(0,0,0,.08)" stroke-width="1"/></svg>';
const _APP_GLYPHS = [
  // 放在文件浏览关键词之前，应用列表与最近应用共用同一份图。
  [/浏览器|browser/i, BROWSER_ART],
  // 素材自带正方形底板、柔光边缘与白色 >_，不再叠加瓷贴或染色。
  [/终端|terminal|shell/i, _appTilePlain("shell", TERMINAL_ART)],
  // 放在 IDE 与泛 note 匹配之前，保持 TaskNote 及旧名称的匹配优先级。
  [/tasknote|notepaper|taskpaper|任务纸|待办清单/i, _TASKNOTE_REVIEWED_SVG],
  // Monaco IDE 使用已确认的极简代码图标；保留既有名称与关键词匹配。
  [/monaco|代码编辑|编辑器|(^|[^a-z])(code|ide)([^a-z]|$)|文件浏览|explorer/i,
   _appTilePlain("ide", MONACO_IDE_ART)],
  // 品牌图标(有官方 logo 的应用):直接贴官方图,不自己描 SVG。
  // Excalidraw 官方 PNG 为 180px 白底，中央图形占 26–154；放大使图形宽 40/48，
  // 白底铺满瓷贴，由超椭圆裁出圆角，四角不裁到图形。PNG 字节不改。
  [/excalidraw/i, _appTile("excalidraw", "#ffffff", "#ffffff",
    '<image href="/app-assets/excalidraw/icon.png" x="-4.125" y="-4.125" width="56.25" height="56.25"/>')],
  [/阅读器|reader/i, _READER_REVIEWED_SVG],
  [/便笺|笔记|便签|备忘|note/i, _NOTE_REVIEWED_SVG],
  [/指标|面板|看板|统计|分析|测算|容量|dashboard|metric|report/i, _appTile("metric", "#4f90dc", "#2961bd",
    '<svg x="8" y="8" width="32" height="32" viewBox="0 0 32 32" data-desk-scattered="45" aria-hidden="true"><g fill="none" stroke="#fff" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 3.5v21c0 2.3 1.3 3.5 3.5 3.5h20M11 21v-7M18 21V9M25 21V4"/></g></svg>')],
];
// icon 是应用自己声明的图标。填成站内图片路径时直接用它,不再按名字猜——终端这类有既定
// 形象的应用,一眼认出来比按首字母配色有用。只认站内绝对路径,不认外链:图标随 payload
// 发行,不该在启动时依赖网络。
function _appIconHTML(label, key, extra, desc, icon) {
  const ic = String(icon || "");
  if (/^\/[\w./-]+\.(png|jpe?g|svg|webp)$/i.test(ic)) {
    // 声明的图片已有自己的造型，原样展示，不额外补底板或缩小图形。
    return `<div class="ap-ic img${extra ? " " + extra : ""}"><img src="${escapeHtml(ic)}" alt=""></div>`;
  }
  const hay = `${label} ${desc || ""} ${key || ""}`;
  for (const [re, tile] of _APP_GLYPHS) {
    if (re.test(hay)) return `<div class="ap-ic tile${extra ? " " + extra : ""}">${tile}</div>`;
  }
  const g = escapeHtml((String(label).trim()[0] || "·").toUpperCase());
  return `<div class="ap-ic${extra ? " " + extra : ""}" style="background-color:${_appColor(key || label)}">${g}</div>`;
}
// 最近打开过的应用。与程序坞那份「钉住」不是一回事:钉住是「我常用」,这里是「我刚用过」,
// 顶栏只摆几枚,够顺手回到刚才那个应用即可。记在唯一的打开入口上,各处入口都会经过这里。
const _APP_RECENT_MAX = 8;
const _APP_RECENT_SHOW = 4;      // 顶栏摆几枚
function _appRecent() {
  try {
    const v = JSON.parse(localStorage.getItem("cd_app_recent") || "[]");
    return Array.isArray(v) ? v : [];
  } catch { return []; }
}
function _appRecentPush(key) {
  if (!key) return;
  const list = [key, ..._appRecent().filter((k) => k !== key)].slice(0, _APP_RECENT_MAX);
  try { localStorage.setItem("cd_app_recent", JSON.stringify(list)); } catch {}
  renderHeadRecent();
}
// 顶栏右侧那几枚:最近打开过的应用,点一下回到它。已经开着的切过去,没开的现开——
// 判据见 _appRunningPage。
//
// 只给会话页。应用页自己的页头上摆一排别的应用,读起来像是这个应用的功能;而这一排的用处
// 是「看会话时顺手回到刚用过的那个应用」,它属于会话那一侧。判据取 #overlay 的 hs-head——
// showOverlay 就是按「这一页是不是会话页」切的这个类,不另立一套。
function renderHeadRecent() {
  const host = document.getElementById("ov-recent");
  if (!host) return;
  const closeNow = () => {
    if (host._recentCloseTimer) { clearTimeout(host._recentCloseTimer); host._recentCloseTimer = 0; }
    host.classList.remove("is-open");
  };
  if (!host._recentHoverBound) {
    host._recentHoverBound = true;
    const openNow = () => {
      if (host._recentCloseTimer) { clearTimeout(host._recentCloseTimer); host._recentCloseTimer = 0; }
      if (!host.hidden && host.childElementCount > 0) host.classList.add("is-open");
    };
    const scheduleClose = () => {
      if (host._recentCloseTimer) clearTimeout(host._recentCloseTimer);
      host._recentCloseTimer = setTimeout(() => {
        host._recentCloseTimer = 0;
        if (!host.matches(":hover") && !host.contains(document.activeElement)) {
          host.classList.remove("is-open");
        }
      }, 180);
    };
    host.addEventListener("mouseenter", openNow);
    host.addEventListener("mouseleave", scheduleClose);
    host.addEventListener("focusin", openNow);
    host.addEventListener("focusout", (ev) => {
      if (!host.contains(ev.relatedTarget) && !host.matches(":hover")) closeNow();
    });
  }
  const ov = document.getElementById("overlay");
  if (!ov || !ov.classList.contains("hs-head")) { closeNow(); host.innerHTML = ""; host.hidden = true; return; }
  const byKey = new Map(_allApps().map((x) => [x.key, x]));
  const rows = _appRecent().map((k) => byKey.get(k)).filter(Boolean).slice(0, _APP_RECENT_SHOW);
  // 不足数就拿程序坞钉住的那几个补齐(默认即前几个应用)。刚用过的排在前面,后面是常用的。
  // 只按「最近」摆的话,头一次用是空的、用过一次是孤零零一枚——而这一排的价值恰恰在这时候。
  const has = new Set(rows.map((x) => x.key));
  for (const x of _allApps()) {
    if (rows.length >= _APP_RECENT_SHOW) break;
    if (has.has(x.key)) continue;
    has.add(x.key);
    rows.push(x);
  }
  host.innerHTML = "";
  host.hidden = !rows.length;
  if (host.hidden) closeNow();
  for (const x of rows) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "ov-rc";
    b.title = x.a.label;
    b.innerHTML = _appIconHTML(x.a.label, x.key, "", x.a.desc, x.a.icon);
    b.onclick = () => {
      closeNow();
      b.blur();
      const pg = _appRunningPage(x);
      if (pg) showAppSide(pg); else _openDomainApp(x.a, x.domainId, "side");
    };
    host.appendChild(b);
  }
}
function _openDomainApp(a, domainId, placement = "main") {
  if (a.page === "lark-events") { toast(DeskI18n.tx("此应用已下线")); return null; }
  closeResourcePage(false);
  const compact = placement === "side" && !a.agentic;
  if (!compact && typeof hideAppSide === "function") hideAppSide();
  _appRecentPush(_appKey(a));
  let opened = null;
  // 终端:后端起一个真的 PTY,前端用 xterm 挂上去,不是一张 HTML 页。少了这一支就会当成
  // 普通网页应用去找 pages/shell.html——那个文件从来不存在,于是每次打开都是一句「还没有
  // 此页」(2026-08-13 用户实见)。
  // 多个 shell 并列成这个应用的内部标签(app-terminal.js),所以点应用是「打开终端」,
  // 已经开着就切回去;再要一个 shell 走标签条上的「+」。
  if (a.page === "shell") opened = openTerminalApp({ title: a.label, show: !compact });
  // 浏览器:网页在这个应用内部并列成标签,地址栏与前进后退归它自己(app-browser.js)。
  // 与终端同理,它不是一张 HTML 页,没有 pages/browser.html 可加载。
  else if (a.page === "browser") opened = openBrowserApp(!compact);
  // 文件浏览器是只读单例：从应用面板打开时落到当前工作流；从对话链接打开时由
  // openFileBrowser 直接把 root/path 交给同一页。不要按普通 iframe 应用重复开页。
  else if (a.page === "file-browser") opened = openFileBrowserApp(!compact, domainId);
  // Monaco IDE 有自己的“已开目录”标签与延迟加载宿主，不能按普通 iframe 应用另开一份。
  else if (a.page === "files") opened = openFilesApp(!compact, domainId);
  // glass:这一页自带半透明底,要让浮层放行窗口的 vibrancy(见 style.css 的 #overlay.glass)。
  // 由应用自己声明——大多数页面是不透明的,浮层默认给它们一层实底,免得桌面壁纸透上来晃眼。
  else if (!a.agentic) opened = openPage(pageUrl(a, domainId), a.label,
                                         { app: true, appid: a.uid || a.id, glass: !!a.glass,
                                           chromeless: !!a.chromeless }, !compact);
  else opened = openAgenticApp(a, domainId);
  if (compact) {
    Promise.resolve(opened).then((value) => {
      const p = value && value.app && value.el ? value : _appRunningPage({ a });
      if (p) showAppSide(p);
    });
  }
  return opened;
}
async function _renderAppsPage(host) {
  host._catalogVersion = _appCatalogVersion();
  const scroll = _resourceScroll("apps"), top = scroll?.scrollTop || 0;
  // 应用数据刷新时保留输入节点和输入状态，不打断焦点或输入法。
  if (!host.querySelector(".ap-launcher-search")) {
    host.innerHTML = '<div class="apps-page apps-launchpad"><label class="ap-launcher-search">'
      + '<svg viewBox="0 0 32 32" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round"><circle cx="13.7" cy="13.7" r="8.7"/><path d="m20.1 20.1 6.7 6.7"/></svg>'
      + '<input class="ap-q" type="search" autocomplete="off" spellcheck="false"></label>'
      + '<div class="ap-empty ap-launcher-status" role="status" hidden></div><div class="ap-cats"></div></div>';
    const input = host.querySelector(".ap-q");
    DeskI18n.bind(input, "apps.search", {}, "placeholder");
    DeskI18n.bind(input, "apps.search", {}, "aria-label");
    input.addEventListener("compositionend", () => input.dispatchEvent(new Event("input", { bubbles: true })));
  }
  const input = host.querySelector(".ap-q"), cats = host.querySelector(".ap-cats");
  const status = host.querySelector(".ap-launcher-status");
  // 官方在前、本地在后，合成一格。
  const pool = ({ a }) => (a._source === "official" ? 0 : 1);
  const installedApps = _allApps().sort((x, y) => pool(x) - pool(y));
  const render = () => {
    const query = input.value.trim().toLowerCase();
    const rows = installedApps.filter(({ a }) => !query ||
      [a.label, a.desc].some(text => String(text ?? "").toLowerCase().includes(query)));
    cats.replaceChildren();
    status.hidden = rows.length > 0;
    if (!rows.length) {
      DeskI18n.bind(status, query ? "apps.noMatch" : "apps.empty.all");
      return;
    }
    const list = document.createElement("div"); list.className = "ap-grid";
    for (const { a, domainId } of rows) {
      const tile = document.createElement("button"); tile.type = "button"; tile.className = "ap-tile";
      if (a.desc) tile.title = a.desc;
      tile.innerHTML = _appIconHTML(a.label, a.uid || a.id || a.label, "lg", a.desc, a.icon)
        + '<span class="ap-tname">' + escapeHtml(a.label) + '</span>';
      tile.onclick = () => _openDomainApp(a, domainId);
      list.appendChild(tile);
    }
    cats.appendChild(list);
  };
  const filter = () => {
    render();
    if (scroll) scroll.scrollTop = 0;
  };
  input.oninput = (event) => { if (!event.isComposing) filter(); };
  render(); _resourcePaintNav();
  if (scroll) scroll.scrollTop = top;
}
