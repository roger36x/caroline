// 由 app-settings.js 分拆(2026-08-27,纯搬移;specs/2026-08-27-repo-partition-2.md),第 1/4 片
// 软件安装、订阅授权与 API 配置是三份独立状态。不能从其中一份推断另外两份。
const _smText = (key, args = {}) => DeskI18n.t('connections.' + key, args);

function openSettings() {
  // 设置是临时配置任务，不再替换主区导航。保留原页面在背后，关闭后会话、滚动位置与
  // 右侧应用都原样在场；配置表单和接口仍复用原来的真实节点。
  const modal = $("#settings-modal");
  const body = $("#sm-body");
  modal.hidden = false;
  document.body.classList.add("settings-dialog-open");
  body.className = "settings-center-live";
  body.innerHTML = '<div class="sm-page"><nav id="sm-nav" class="sm-inner-nav" aria-label="' + DeskI18n.txh("设置目录") + '"></nav>'
    + '<section class="sm-settings-content">'
    + '<div id="sm-settings-scroll"><div id="sm-host"><div class="sm-loading">' + DeskI18n.txh("加载中…") + '</div></div></div>'
    + '</section></div>';
  _renderSettingsNav();
  _wireSettingsSearch(body);
  // 目录与正文分开落地。正文某一节渲染失败时，主区目录仍可见并保持可理解的页面结构。
  const paintNav = () => {
    if (!document.getElementById("sm-host") || !document.getElementById("sm-nav")) return;
    _activateSettingsView(_smActiveView);
  };
  const ready = renderSettings().then(paintNav, (e) => {
    const host = document.getElementById("sm-host");
    if (host) host.innerHTML = `<div class="sm-loading">${DeskI18n.txh("设置渲染失败：{error}", { error: e && e.message || e })}</div>`;
    paintNav();
    console.error("renderSettings", e);   // 不吞:只剩一行提示的话,这类错误没有现场可查
  });
  $("#sm-settings-scroll").scrollTop = 0;
  const back = $("#sm-back");
  (back.getClientRects().length ? back : $("#sm-close")).focus();
  return ready;
}

// 从会话里「调整上限」过来：直接停在那一项，并短暂标出位置。
async function openHopLimitSettings() {
  _smActiveView = "assistants";
  await openSettings();
  const section = document.querySelector("#sm-host .sm-collab-section");
  if (!section) return;
  section.classList.add("sm-located");
  section.scrollIntoView({ block: "nearest" });
  section.querySelector("select")?.focus({ preventScroll: true });
}

let _smActiveView = "engines";
let _smSearchKeyHandler = null;
let _smEngineDialog = null;

function _closeSettingsEngineDialog() {
  const modal = _smEngineDialog;
  if (!modal) return;
  modal.hidden = true;
  document.body.classList.remove("sm-engine-dialog-open");
  if (modal._smOnKey) document.removeEventListener("keydown", modal._smOnKey);
  _smEngineDialog = null;
}

function _clearSettingsEngineDialogs() {
  _closeSettingsEngineDialog();
  document.querySelectorAll(".sm-engine-modal").forEach((modal) => modal.remove());
}

function _openSettingsEngineDialog(modal) {
  if (!modal) return;
  _closeSettingsEngineDialog();
  _smEngineDialog = modal;
  modal.hidden = false;
  document.body.classList.add("sm-engine-dialog-open");
  modal._smOnKey = (event) => { if (event.key === "Escape") _closeSettingsEngineDialog(); };
  document.addEventListener("keydown", modal._smOnKey);
  modal.querySelector(".sm-engine-dialog-close")?.focus();
}
const _SM_NAV_MODEL = [
  { items: [
    { id: "appearance", title: "外观与行为" },
  ] },
  { title: "模型与引擎", items: [
    { id: "engines", title: "AI 引擎" },
    { id: "subscriptions", title: "订阅账号", keywords: "登录 授权 订阅 ChatGPT Claude Google login" },
    { id: "api-services", title: "API 服务", keywords: "密钥 key 网关 Base URL OpenAI Anthropic Google Gemini DeepSeek OpenRouter" },
    { id: "enterprise-services", title: "企业授权服务", keywords: "企业授权 组织账号 模型目录 enterprise authorization" },
  ] },
  { title: "连接", items: [
    { id: "network", title: "网络与代理" },
    { id: "browser", title: "浏览器操控" },
    { id: "phone", title: "手机连接" },
    { id: "intranet", title: "工作工具" },
  ] },
  { title: "助理", items: [{ id: "assistants", title: "助理", keywords: "协作 自动转手 上限 确认投递 已删除 恢复 collaboration hops limit deleted restore" }] },
  { title: "系统", items: [
    { id: "system-arrangements", title: "系统安排" },
    { id: "setup", title: "首次设置" },
    { id: "usage", title: "Token 用量" },
    { id: "stats", title: "任务统计" },
    { id: "debug", title: "调试" },
  ] },
];
const _SM_VIEW_COPY = {
  appearance: ["外观与行为", "调整当前设备的界面语言与主题。"],
  engines: ["AI 引擎", "安装和更新本机引擎。运行参数在会话中调整。"],
  subscriptions: ["订阅账号", "通过官方引擎登录。订阅额度和 API 费用分开结算。"],
  "api-services": ["API 服务", "按用量计费。订阅额度用完时，不会自动切换到 API。"],
  "enterprise-services": ["企业授权服务", "使用企业账号已有的模型权限，不需要填写 API Key。"],
  network: ["网络与代理", "配置本机的网络连接方式，统一浏览器、AI 引擎与安装下载。"],
  browser: ["浏览器操控", "查看内置浏览器能力、授权路径与站点权限。"],
  phone: ["手机连接", "通过可信局域网或 Tailscale，将手机连接到 Caroline。"],
  intranet: ["工作工具", "管理 lark-cli 的登录状态。"],
  assistants: ["助理", "调整助理之间的协作方式，管理已删除的助理。"],
  "system-arrangements": ["系统安排", "查看随 Caroline 运行的后台任务及其状态。"],
  setup: ["首次设置", "检查运行环境与登录状态。"],
  usage: ["Token 用量", "从日期定位异常，再按助理和会话追溯来源。"],
  stats: ["任务统计", "查看助理的任务完成情况。"],
  debug: ["调试", "开发用开关：日志悬浮窗与导航控制。"],
};

function _leaveSettings() {
  document.querySelectorAll('.sm-phone-section .sm-phone-cards').forEach((cards) => cards.replaceChildren());
  if (typeof globalThis._carolinePhoneSettingsProvider?.cleanup === "function") {
    document.querySelectorAll('.sm-phone-section').forEach((sec) => globalThis._carolinePhoneSettingsProvider.cleanup(sec));
  }
  _clearSettingsEngineDialogs();
  $("#settings-modal").hidden = true;
  document.body.classList.remove("settings-dialog-open");
  if (_smSearchKeyHandler) {
    document.removeEventListener("keydown", _smSearchKeyHandler);
    _smSearchKeyHandler = null;
  }
}

// 设置页目录只保留可操作项。分组仍留在数据模型里供搜索与维护使用，视觉上不再插入
// 不可点击的二级标题，避免窄版面被标题和组间距拉得过长。
function _renderSettingsNav() {
  const el = $("#sm-nav");
  if (!el) return;
  el.innerHTML = "";
  const title = document.createElement("div");
  title.className = "sm-nav-title";
  title.textContent = "设置";
  DeskI18n.bind(title, 'nav.settings');
  el.innerHTML = '<div class="sm-settings-search"><span class="sm-settings-search-icon"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-3.5-3.5"></path></svg></span>'
    + '<input id="sm-settings-search" type="search" placeholder="搜索设置" autocomplete="off" aria-label="搜索设置">'
    + '<kbd>' + (document.documentElement.classList.contains('desk-windows-shell') ? 'Ctrl K' : '⌘ K')
    + '</kbd><div class="sm-settings-search-results" hidden></div></div>';
  DeskI18n.bind(el.querySelector('#sm-settings-search'), 'settings.search', {}, 'placeholder');
  DeskI18n.bind(el.querySelector('#sm-settings-search'), 'settings.search', {}, 'aria-label');
  el.appendChild(title);
  const back = document.createElement("button");
  back.type = "button";
  back.id = "sm-back";
  back.setAttribute("aria-label", "返回，关闭设置");
  back.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m10 3-5 5 5 5"/></svg><span>返回</span>';
  DeskI18n.bind(back, 'settings.close', {}, 'aria-label');
  DeskI18n.bind(back.querySelector('span'), 'settings.return');
  back.onclick = _leaveSettings;
  el.appendChild(back);
  for (const group of _SM_NAV_MODEL) {
    for (const item of group.items) {
      const row = document.createElement("button"); row.type = "button";
      row.className = "asset-item sm-nav-row";
      row.dataset.settingsView = item.id;
      row.innerHTML = `<span class="ai-title">${escapeHtml(item.title)}</span>`;
      DeskI18n.bind(row.querySelector('.ai-title'), 'settings.' + item.id, {}, 'text', item.title);
      row.onclick = () => _activateSettingsView(item.id);
      el.appendChild(row);
    }
  }
  const update = document.createElement("div");
  update.className = "sm-nav-update";
  update.innerHTML = '<button type="button" id="smp-update" aria-label="检查更新">'
    + '<span class="sm-update-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
    + '<path d="M12 3v11m-4-4 4 4 4-4"/><path d="M5 15v4h14v-4"/></svg></span>'
    + '<small id="smp-update-status" role="status" aria-live="polite"></small></button>';
  DeskI18n.bind(update.querySelector('#smp-update'), 'settings.update', {}, 'aria-label');
  update.querySelector("#smp-update").onclick = () => openUpdateTUI();
  el.appendChild(update);
  _paintSettingsNav();
}

function _paintSettingsNav() {
  document.querySelectorAll("#sm-nav .sm-nav-row").forEach((row) => {
    row.classList.toggle("active", row.dataset.settingsView === _smActiveView);
  });
}

function _wireSettingsSearch(host) {
  const input = host.querySelector("#sm-settings-search");
  const results = host.querySelector(".sm-settings-search-results");
  const flat = _SM_NAV_MODEL.flatMap((group) => group.items);
  const close = () => { results.hidden = true; results.innerHTML = ""; };
  const open = () => {
    const q = input.value.trim().toLowerCase();
    if (!q) { close(); return; }
    const hits = flat.filter((item) => (item.title + ' ' + (item.keywords || '') + ' ' + DeskI18n.t('settings.' + item.id)).toLowerCase().includes(q)).slice(0, 6);
    results.innerHTML = hits.length ? hits.map((item) =>
      `<button type="button" data-settings-result="${escapeHtml(item.id)}">${escapeHtml(DeskI18n.t('settings.' + item.id))}</button>`
    ).join("") : `<span>${escapeHtml(DeskI18n.t('settings.noMatch'))}</span>`;
    results.hidden = false;
  };
  input.oninput = open;
  input.onkeydown = (event) => {
    if (event.key === "Escape") { close(); input.blur(); }
    if (event.key === "Enter") {
      const first = results.querySelector("[data-settings-result]");
      if (first) { event.preventDefault(); _activateSettingsView(first.dataset.settingsResult); close(); }
    }
  };
  results.onclick = (event) => {
    const hit = event.target.closest("[data-settings-result]");
    if (!hit) return;
    _activateSettingsView(hit.dataset.settingsResult); close(); input.value = "";
  };
  input.onblur = () => setTimeout(close, 120);
  if (_smSearchKeyHandler) document.removeEventListener("keydown", _smSearchKeyHandler);
  _smSearchKeyHandler = (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && document.getElementById("sm-host")) {
      event.preventDefault(); input.focus(); input.select();
    }
  };
  document.addEventListener("keydown", _smSearchKeyHandler);
}
// 设置页按中文原文成批接入翻译（DeskI18n.tx）。切换语言时按缓存重绘整页并回到原位置；
// 未保存的输入会随重绘清空，与重新打开设置一致。
globalThis.addEventListener?.("desk-locale", () => {
  const modal = document.getElementById("settings-modal");
  if (!modal || modal.hidden || !document.getElementById("sm-host") || !_smCache) return;
  const top = document.getElementById("sm-settings-scroll")?.scrollTop || 0;
  const focusLanguage = document.activeElement?.matches?.("#sm-host [data-desk-language]");
  renderSettings().then(() => {
    const scroller = document.getElementById("sm-settings-scroll");
    if (scroller) scroller.scrollTop = top;
    if (focusLanguage) document.querySelector("#sm-host [data-desk-language]")?.focus();
  });
});
let _smCache = null;   // 设置数据缓存:再次打开直接渲染,不再闪"加载中";保存/登录后置空重取
// 启动后台预热设置缓存:后端逐引擎登录探测首访 2s+,预热后用户点开设置命中 _smCache 秒开
async function prefetchSettings() {
  if (_smCache) return;
  try {
    const s = await api("/workbench/settings", { timeout: 15000 });
    if (!_smCache) _smCache = { s };
    if (typeof syncEngineReadiness === "function") syncEngineReadiness(s);
  } catch {}
}
async function renderSettings() {
  const body = document.getElementById("sm-host") || $("#sm-body");
  let s;
  if (_smCache) {
    ({ s } = _smCache);   // 命中缓存:跳过请求与占位,直接渲染
  } else {
    body.innerHTML = '<div class="sm-loading">' + DeskI18n.txh("加载中…") + '</div>';
    try {
      s = await api("/workbench/settings", { timeout: 15000 });
    } catch (e) { body.innerHTML = `<div class="sm-loading">${DeskI18n.txh("读取失败：{error}", { error: e.message })}</div>`; return; }
    _smCache = { s };
  }
  if (typeof syncEngineReadiness === "function") syncEngineReadiness(s);
  applyTheme(s.ui && s.ui.theme);
  _clearSettingsEngineDialogs();
  body.innerHTML = "";
  // 分组:偏好 / AI 引擎 / 工具与连接 / 统计。11 个小节原来是写入顺序平铺,偏好、
  // 凭证、基础设施、统计四类混在一起,新功能都是往末尾接(2026-08-24 审阅发现)。
  // 分组只改容器,各小节内部的渲染逻辑一行没动;四个容器提前建好并立刻按目标顺序
  // 挂上 body,下面各小节该往哪个容器 appendChild,只是把原来的 body.appendChild(x)
  // 换成 g某某.appendChild(x)——容器此刻还是空的,填的时机不影响它在页面里的位置。
  const gPref = smGroup("偏好");
  const gEngine = smGroup("AI 引擎");
  const gTools = smGroup("工具与连接");
  const gStats = smGroup("统计");
  body.append(gPref, gEngine, gTools, gStats);
  const collab = smSection("协作", "", ICONS.share);
  _routeSettingsSection(collab, "assistants");
  collab.classList.add("sm-collab-section");
  renderHopLimitSettings(collab, s.collaboration);
  gTools.appendChild(collab);
  const archived = smSection("已删除助理", "删除的助理保留在这里，可以恢复，或彻底删除会话、工作目录和记忆。", ICONS.trash);
  _routeSettingsSection(archived, "assistants");
  archived.classList.add("sm-archived-section");
  gTools.appendChild(archived);   // 内容在切到这一页时才读取，删除助理后再打开即是最新状态
  const systemArrangements = smSection("系统安排", "记忆引擎跟随 Caroline 运行。", ARR_SYS_ICONS.memory);
  _routeSettingsSection(systemArrangements, "system-arrangements");
  gTools.appendChild(systemArrangements);
  renderSystemArrangementsSettings(systemArrangements);
  const put = (payload, btn, after) => {
    if (btn) { btn.disabled = true; btn.textContent = DeskI18n.tx("保存中…"); }
    return api("/workbench/settings", { method: "PUT", headers: { "content-type": "application/json" },
                                        body: JSON.stringify(payload), timeout: 25000 })
      .then(() => { _smCache = null; if (after) after(); else renderSettings(); })   // 改完置空缓存,重取最新
      .catch((e) => { _smCache = null; alert(DeskI18n.tx("保存失败：{error}", { error: e.message })); renderSettings(); });
  };

  // ===== 外观:当前端的深浅偏好 =====
  // 这项刻意不走 /workbench/settings:桌面壳与各浏览器各自有独立 localStorage,
  // 因而可以分别固定为浅色或深色,不会由其中一端覆盖另外两端。
  const ap = smSection("外观", "仅当前设备，不随系统外观变化。", ICONS.moon);
  const apChoices = document.createElement("div"); apChoices.className = "sm-theme-list";
  const apCurrent = themePreference() || ((s.ui && s.ui.theme) === "light" ? "light" : "dark");
  [
    ["light", "浅色", "#f4f4f4"],
    ["dark", "深色", "#292929"],
  ].forEach(([id, label, swatch]) => {
    const choice = document.createElement("button"); choice.type = "button";
    choice.className = "sm-theme" + (id === apCurrent ? " on" : "");
    const dot = document.createElement("span"); dot.className = "sm-theme-dot";
    dot.style.setProperty("--swatch", swatch);
    const text = document.createElement("span"); text.textContent = label;
    DeskI18n.bind(text, 'theme.' + id, {}, 'text', label);
    choice.append(dot, text);
    choice.onclick = () => {
      setThemePreference(id);
      apChoices.querySelectorAll(".sm-theme").forEach((el) => el.classList.toggle("on", el === choice));
      applyTheme(s.ui && s.ui.theme);                           // 立即生效,不等重开
      refreshStandaloneThemeChrome();                           // iOS 主屏状态栏只在启动时取色
    };
    apChoices.appendChild(choice);
  });
  const apLanguage = DeskI18n.picker(); apLanguage.className = "sm-language-row";
  ap.appendChild(apLanguage);
  ap.appendChild(apChoices);
  _routeSettingsSection(ap, "appearance");
  gPref.appendChild(ap);
  window.mountTurnNotifySettings?.(gPref, (section) => _routeSettingsSection(section, "appearance"));

  const cl = smSection("Claude Code", "", BRAND_ICONS.claude);
  const cx = smSection("Codex", "", BRAND_ICONS.codex);
  const pi = smSection("Pi Coding", "", BRAND_ICONS.pi);
  _routeSettingsSection(cl, "engines", { engine: "claude" });
  _routeSettingsSection(cx, "engines", { engine: "codex" });
  _routeSettingsSection(pi, "engines", { engine: "pi" });
  gEngine.appendChild(cl);
  gEngine.appendChild(cx);
  gEngine.appendChild(pi);
  if (s.freehand?.supported) {
    const fh = smSection("Freehand", "", BRAND_ICONS.freehand);
    _routeSettingsSection(fh, "engines", { engine: "freehand" });
    gEngine.appendChild(fh);
  }
  if (s.antigravity?.supported) {
    const agy = smSection("Antigravity", "", BRAND_ICONS.antigravity);
    _routeSettingsSection(agy, "engines", { engine: "antigravity" });
    gEngine.appendChild(agy);
  }
  _smConnections(gEngine, s);

  // Caroline 阅读主题:CC 自定义主题(柔化正文对比+舒适 diff 配色),开关写 ~/.claude(新会话生效)。
  // 异步回填;旧后端 404(路由需重启 Caroline)时整行不出现。
  if (_smCanManage()) (async () => {
    let st2 = null;
    try { st2 = await api("/workbench/claude-theme", { timeout: 8000 }); } catch { return; }
    if (!st2 || !cl.isConnected) return;
    const row = document.createElement("div"); row.className = "sm-prov-head it-login-row";
    row.innerHTML = '<span class="it-name-cell"><span class="pv-name">' + DeskI18n.txh("Caroline 阅读主题") + '</span>' +
      '<span class="pv-id-sub">' + DeskI18n.txh("新会话生效") + '</span></span>';
    const state = document.createElement("span");
    const paint = (on) => { state.className = "pv-state " + (on ? "on" : "off"); state.innerHTML = (on ? _PV_CHECK : "") + (on ? DeskI18n.txh("已启用") : DeskI18n.txh("未启用")); };
    paint(st2.enabled);
    const sw = document.createElement("button"); sw.type = "button";
    sw.className = "sm-switch" + (st2.enabled ? " on" : "");
    sw.onclick = async () => {
      const v = !sw.classList.contains("on");
      sw.disabled = true;
      try {
        await api("/workbench/claude-theme", { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ enable: v }) });
        sw.classList.toggle("on", v); paint(v);
      } catch (e) { alert(DeskI18n.tx("切换失败：{error}", { error: e.message })); }
      sw.disabled = false;
    };
    row.append(state, sw);
    cl.appendChild(row);
  })();
  const network = smSection("网络与代理", "保存本机配置，不修改系统代理。", ICONS.browser);
  _routeSettingsSection(network, "network");
  gTools.appendChild(network);
  renderNetworkSection(network);

  // ===== Caroline 内置浏览器操控：常驻能力，权限在每次使用的正确边界上确认 =====
  const brw = smSection("浏览器操控",
    "助理可直接使用隔离网页；登录态网页按站点授权，当前标签页由你主动交给助理。",
    ICONS.browser);
  _routeSettingsSection(brw, "browser");
  gTools.appendChild(brw);
  renderBrowserSection(brw);   // 异步填充：App Control 状态与授权（不进 _smCache）

  const phone = smSection("手机连接", "", ICONS.laptop);
  phone.classList.add("sm-phone-section");
  // 连接方式各用独立卡片，外层仅负责卡片间距。
  phone.querySelector(".sm-card").className = "sm-phone-cards";
  _routeSettingsSection(phone, "phone");
  gTools.appendChild(phone);

  // ===== 首次设置:下面几节的总入口。它按依赖顺序把「装 → 登录 → 远程」串起来,
  // 并显示当前该做哪一步;各节自己的操作仍在下面(见 app-settings-setup.js)。=====
  const su = smSection("首次设置", "", ICONS.laptop);
  _routeSettingsSection(su, "setup");
  {
    const row = document.createElement("div"); row.className = "sm-prov-head it-login-row";
    row.innerHTML = '<span class="it-name-cell"><span class="pv-name">' + DeskI18n.txh("设置向导") + '</span>'
      + '<span class="pv-id-sub">' + DeskI18n.txh("环境与登录检查") + '</span></span>';
    const pill = document.createElement("span"); pill.className = "pv-state off"; pill.textContent = DeskI18n.tx("检测中…");
    const b = document.createElement("button"); b.className = "sm-link-btn"; b.textContent = DeskI18n.tx("打开");
    b.onclick = () => openSetupGuide({});
    row.append(pill, b);
    su.appendChild(row);
    // 进度异步回填:这一条要问四处状态,不挡设置页其余部分渲染。旧后端没有这个端点就不显示。
    // 这一条同样不挤启动窗:它要问装机、登录、远程访问四处状态,本机实测 117~161ms,
    // 经隧道再加一次往返。设置页此刻多半还没被打开,晚一点回填看不出来。
    _idle(() => api("/workbench/setup", { timeout: 20000 }).then((st) => {
      if (!st || !st.total) return;
      pill.className = "pv-state " + (st.complete ? "on" : "off");
      pill.textContent = st.complete ? DeskI18n.tx("已就绪") : `${st.done} / ${st.total}`;
    }).catch(() => { pill.textContent = ""; }));
  }
  // smSection 只建节点不挂载(它重载了 appendChild 让内容落进卡内,但自己要调用方挂)。
  // 漏了这一行的后果是"代码全在、端点正常、页面上没有"——最难查的一类:
  // 从合包里 grep 得到、从接口取得到,唯独看不见(2026-09-01 用户实见)。
  gTools.appendChild(su);

  // ===== 工作工具登录:lark-cli。点按钮开预填命令的终端,回车执行,跟随浏览器/二维码完成 =====
  const it = smSection("登录状态", "", ICONS.lock);
  _routeSettingsSection(it, "intranet");
  const loginBtns = [
    ["lark", "lark-cli", DeskI18n.tx("飞书文档与消息"), "lark-cli auth login", DeskI18n.tx("lark-cli 登录 · auth login")],
  ];
  const itPills = {};
  for (const [key, name, sub, cmd, head] of loginBtns) {
    // 三列 grid 共享列线:名称 1fr / 状态定宽 / 按钮定宽(拉伸等宽),状态与按钮跨行对齐
    const row = document.createElement("div"); row.className = "sm-prov-head it-login-row";
    row.innerHTML = `<span class="it-name-cell"><span class="pv-name">${escapeHtml(name)}</span><span class="pv-id-sub">${escapeHtml(sub)}</span></span>`;
    const pill = document.createElement("span"); pill.className = "pv-state off"; pill.textContent = DeskI18n.tx("检测中…");
    const b = document.createElement("button"); b.className = "sm-link-btn"; b.textContent = DeskI18n.tx("登录");
    b.onclick = () => openLoginTUI(cmd, head);
    row.append(pill, b);
    itPills[key] = { pill, btn: b };
    it.appendChild(row);
  }
  // 登录态异步回填(接口不存在(旧后端)时静默降级为不显示状态)。
  // 后端只读缓存立刻回,真正去问 CLI 的活在它的后台线程里,可能要几十秒。
  // 所以第一次打开会拿到 pending,这里隔一会儿再取一次,取到结果为止,最多试几轮。
  let itTries = 0;
  const itPaint = (st2) => {
    let pending = false;
    for (const [key, { pill, btn }] of Object.entries(itPills)) {
      const r2 = (st2 || {})[key];
      if (!r2) { pill.remove(); continue; }
      if (r2.pending) {
        pending = true;
        pill.textContent = DeskI18n.tx("查询中…");
        pill.className = "pv-state off";
        continue;
      }
      if (!r2.installed) { pill.textContent = DeskI18n.tx("未安装"); pill.className = "pv-state off"; btn.disabled = true; continue; }
      // 钥匙串读不到:登着,但凭证取不出来。显示成「未登录」的话人会去点登录,
      // 而那条路修不好这件事——按钮要换成 lark-cli 自己给的那条修复命令。
      if (r2.keychain) {
        pill.textContent = DeskI18n.tx("钥匙串受阻");
        pill.className = "pv-state off";
        pill.title = r2.why || DeskI18n.tx("读不到 macOS 钥匙串");
        btn.textContent = DeskI18n.tx("修复");
        btn.onclick = () => openLoginTUI(r2.fix || "lark-cli config keychain-downgrade",
                                         DeskI18n.tx("解除钥匙串限制 · {command}", { command: r2.fix || "config keychain-downgrade" }));
        continue;
      }
      // 「查不到」单成一档,不并进「未登录」:状态查询超过后端上限时问不出结果。
      // 吞成未登录的话,登着也显示未登录,照着那枚「登录」钮去做是白跑一趟。
      if (r2.unknown) {
        pill.textContent = DeskI18n.tx("查不到");
        pill.className = "pv-state off";
        pill.title = r2.why || DeskI18n.tx("状态查询超时");
        btn.textContent = DeskI18n.tx("登录");
        continue;
      }
      pill.innerHTML = (r2.logged_in ? _PV_CHECK : "") + (r2.logged_in ? DeskI18n.txh("已登录") : DeskI18n.txh("未登录"));
      pill.className = "pv-state " + (r2.logged_in ? "on" : "off");
      btn.textContent = r2.logged_in ? DeskI18n.tx("重新登录") : DeskI18n.tx("登录");
    }
    // 还在查就再等一轮。上限 8 次 × 10 秒 = 80 秒;到点还没有就停,
    // 让「查询中」留在那儿——比反复空转好。
    if (pending && ++itTries < 8 && it.isConnected) setTimeout(itFetch, 10000);
  };
  const itFetch = () => api("/workbench/intranet-status", { timeout: 30000 })
    .then(itPaint)
    .catch(() => { for (const { pill } of Object.values(itPills)) pill.remove(); });
  itFetch();
  gTools.appendChild(it);

  // ===== Debug:开关在小节标题行右侧,开了右下角常驻 DEBUG 悬浮钮(app-logdock.js) =====
  const dbg = smSection("调试", "", ICONS.terminal);
  _routeSettingsSection(dbg, "debug");
  const dbgTitle = dbg.querySelector(".sm-title");
  dbgTitle.style.display = "flex"; dbgTitle.style.alignItems = "center";
  const sw = document.createElement("button"); sw.type = "button";
  sw.className = "sm-switch" + (s.ui && s.ui.log_overlay ? " on" : "");
  sw.setAttribute("aria-label", DeskI18n.tx("日志悬浮窗")); sw.style.marginLeft = "auto";
  sw.onclick = () => {
    const v = !sw.classList.contains("on");
    sw.classList.toggle("on", v);
    if (window.LogDock) LogDock.setEnabled(v);   // 立即生效,不等重开
    wbState.ui = { ...(wbState.ui || {}), log_overlay: v };   // 同 theme:同步内存态防 saveState 整份回写覆盖
    put({ ui: { log_overlay: v } }, null, () => {});
  };
  dbgTitle.appendChild(sw);
  gPref.appendChild(dbg);
  // Caroline 导航控制:与调试同版式的独立小节(标题行 + 开关),挂在调试之后,同属 debug 视图。
  // 不再塞进调试的卡片里;卡片空了会被 .sm-card:empty 隐藏。
  window.mountDeskControlSettings?.(gPref);
  // ===== Token 用量:本机 Provider usage 标量，不读取或上传会话正文 =====
  const usage = smSection("Token 用量", "按日期、助理和会话查看本机模型用量。", ICONS.chart);
  _routeSettingsSection(usage, "usage");
  const usageBox = document.createElement("div");
  usage.appendChild(usageBox);
  gStats.appendChild(usage);
  if (typeof renderTokenUsageSettings === "function") renderTokenUsageSettings(usageBox);
  else usageBox.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("统计不可用。") + '</div>';

  // ===== 任务统计:原来长在任务页顶上 =====
  // 挪到这里的理由:任务页要回答的是「现在有什么待办」,那几个数回答的是「最近干得怎么样」。
  // 后者是偶尔回看一次的东西,压在待办前面每次都要先翻过去。放在设置的最后一节。
  // 异步填:它要逐个工作流读任务清单,不该让设置页整体等它。
  const ts = smSection("任务统计", "", ICONS.chart);
  _routeSettingsSection(ts, "stats");
  const tsBox = document.createElement("div");
  tsBox.className = "sm-tasks";
  tsBox.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("读取中…") + '</div>';
  ts.appendChild(tsBox);
  gStats.appendChild(ts);
  renderTaskStatsSection(tsBox);
  _finishSettingsCenter(body, s);
  refreshUpdateStatus();
}

function _smCanManage() { return isLocalView(); }

function _smAction(text, run, className = 'sm-link-btn') {
  const button = document.createElement('button');
  button.type = 'button'; button.className = className; button.textContent = text;
  button.onclick = async () => {
    if (button.disabled) return;
    button.disabled = true;
    try { await run(); }
    catch { alert(_smText('unknownOutcome')); }
    finally { button.disabled = false; }
  };
  return button;
}

// 此处只读固定布尔字段，不将供应商返回的 URL、账号名或配置正文挂入 DOM。
function _smSubscriptionRows(s) {
  const rows = [
    ['codex', 'ChatGPT', 'Codex', 'logged_in'],
    ['claude', 'Claude', 'Claude Code', 'subscription'],
    ['antigravity', 'Google', 'Antigravity', 'logged_in'],
  ];
  return rows.map(([engine, name, client, flag]) => {
    const info = s[engine] || {};
    const supported = engine !== 'antigravity' || info.supported === true;
    const present = supported && info.installed !== false && info[flag] === true;
    const state = !supported ? 'unsupported' : info.installed === false ? 'absent'
      : present ? (engine === 'codex' ? 'record' : 'signedIn')
      : info.unknown || info[flag] !== false ? 'uncertain' : 'signedOut';
    return {engine, name, client, state, present};
  });
}

// API 服务采用 Caroline 自绘的方阵细短斜线外框与几何内芯，不复刻厂商官方标识。
// 引擎/订阅使用圆形光圈（BRAND_ICONS），API 服务使用超椭圆方阵光圈以形成同族区分。
const _SM_PROVIDER_RING = '<path stroke="currentColor" stroke-width="0.72" stroke-linecap="round" d="'
  + 'M15.37 3.18l1.26 -1.26M19.23 3.20l1.31 -1.21M22.96 3.53l1.54 -0.90M26.21 4.91l1.78 0M28.15 7.83l1.54 0.90M28.75 11.52l1.31 1.21'
  + 'M28.82 15.37l1.26 1.26M28.80 19.23l1.21 1.31M28.47 22.96l0.90 1.54M27.09 26.21l0 1.78M24.17 28.15l-0.90 1.54M20.48 28.75l-1.21 1.31'
  + 'M16.63 28.82l-1.26 1.26M12.77 28.80l-1.31 1.21M9.04 28.47l-1.54 0.90M5.79 27.09l-1.78 0M3.85 24.17l-1.54 -0.90M3.25 20.48l-1.31 -1.21'
  + 'M3.18 16.63l-1.26 -1.26M3.20 12.77l-1.21 -1.31M3.53 9.04l-0.90 -1.54M4.91 5.79l0 -1.78M7.83 3.85l0.90 -1.54M11.52 3.25l1.21 -1.31"/>';
const _SM_PROVIDER_ART = {
  openai: '<rect x="10.4" y="9.4" width="11.2" height="13.2" rx="5.6" stroke="currentColor" stroke-width="2.65"/>',
  anthropic: '<path d="M10.2 22.6 14.85 9.8c.35-.95 1.95-.95 2.3 0l4.65 12.8M12.3 17.5h7.4" stroke="currentColor" stroke-width="2.65" stroke-linecap="round" stroke-linejoin="round"/>',
  gemini: '<path d="M21.2 11.4C19.9 10.1 18.1 9.4 16 9.4c-4.1 0-6.8 2.8-6.8 6.6s2.7 6.6 6.8 6.6c2.1 0 3.9-.7 5.3-2v-4.1h-4.9" stroke="currentColor" stroke-width="2.65" stroke-linecap="round" stroke-linejoin="round"/>',
  deepseek: '<path d="M11.3 9.4h4.1c4.2 0 6.9 2.7 6.9 6.6s-2.7 6.6-6.9 6.6h-4.1Z" stroke="currentColor" stroke-width="2.65" stroke-linecap="round" stroke-linejoin="round"/>',
  openrouter: '<path d="M11.4 22.6V9.4h5.1c2.5 0 4.2 1.5 4.2 3.7s-1.7 3.7-4.2 3.7h-5.1m5.3 0 4.1 5.8" stroke="currentColor" stroke-width="2.65" stroke-linecap="round" stroke-linejoin="round"/>',
  custom: '<g stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><path d="M10 12.6h1.4m4.2 0h6.4M10 19.4h6.4m4.2 0H22"/><circle cx="13.5" cy="12.6" r="2.1"/><circle cx="18.5" cy="19.4" r="2.1"/></g>',
};

function _smProviderIcon(id) {
  return `<svg class="sm-provider-icon sm-provider-${id}" viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false"><g fill="none">${_SM_PROVIDER_RING}${_SM_PROVIDER_ART[id]}</g></svg>`;
}

function _smApiRows(s) {
  // 自定义网关的 key 不能归到官方 API；Pi 就绪也不证明有 API Key。
  const rows = [
    ['openai', 'OpenAI', 'codex'], ['anthropic', 'Anthropic', 'claude'], ['gemini', 'Google Gemini'],
    ['deepseek', 'DeepSeek'], ['openrouter', 'OpenRouter'], ['custom', _smText('custom'), 'custom'],
  ];
  return rows.map(([id, name, engine]) => {
    const sources = engine === 'custom' ? ['codex', 'claude'].filter(k => s[k]?.base_url_set === true)
      : engine && !s[engine]?.base_url_set ? [engine] : [];
    const conflict = sources.some(k => s[k]?.source_conflict === true);
    const configured = sources.some(k => s[k]?.api_key_set === true);
    const gateway = engine === 'custom' && sources.length > 0;
    const state = conflict ? 'conflict' : configured ? 'hasKey' : gateway ? 'hasGateway'
      : sources.some(k => s[k]?.unknown && s[k]?.api_key_set !== false) ? 'uncertain' : 'notManaged';
    const clients = sources.filter(k => s[k]?.api_key_set || s[k]?.base_url_set || s[k]?.source_conflict)
      .map(k => k === 'codex' ? 'Codex' : 'Claude Code').join(' / ');
    return {id, name, engine, state, clients, configured};
  });
}

function _smServiceLine(name, detail, state, button, icon) {
  const row = document.createElement('div'); row.className = 'sm-service-line';
  const brand = document.createElement('span'); brand.className = 'sm-engine-entry-brand';
  brand.innerHTML = icon;
  const copy = document.createElement('div'); copy.className = 'sm-service-copy';
  const title = document.createElement('strong'); title.textContent = name;
  const note = document.createElement('small'); note.textContent = detail;
  const status = document.createElement('span'); status.className = 'sm-service-status';
  status.dataset.state = state; status.textContent = _smText(state);
  copy.append(title, note); row.append(brand, copy, status);
  if (button) row.appendChild(button);
  return row;
}

function _smFoot(section, text, action) {
  const foot = document.createElement('div'); foot.className = 'sm-service-foot';
  const info = document.createElement('span'); info.textContent = text;
  foot.appendChild(info);
  if (action) foot.appendChild(action);
  section.appendChild(foot);
}

async function _smRefresh() {
  if (!_smCanManage()) return;
  await api('/workbench/setup', {method:'POST', headers:{'content-type':'application/json'},
    body:JSON.stringify({refresh:true}), timeout:25000});
  _smCache = null;
  if (document.getElementById('sm-host')) await renderSettings();
}

function _smLogin(engine, name) {
  if (!_smCanManage()) return;
  if (engine === 'antigravity') return openAntigravityLogin();
  const command = _setupEngineLogin(engine);
  if (command) return openLoginTUI(command, engine === 'pi' ? DeskI18n.tx('Pi 登录 · 进入后输入 /login')
    : DeskI18n.tx('{name} 登录', { name }), {engine});
}

function _smConnections(group, settings) {
  const sub = smSection(_smText('accounts'), '', ICONS.lock);
  _routeSettingsSection(sub, 'subscriptions');
  sub.classList.add('sm-services');
  const local = _smCanManage();
  for (const item of _smSubscriptionRows(settings)) {
    const {engine, name, client, state, present} = item;
    const action = state === 'unsupported' || !local ? null : state === 'absent'
      ? _smAction(_smText('toEngines'), () => _activateSettingsView('engines'))
      : _smAction(_smText(present ? 'relogin' : 'login'), () => _smLogin(engine, name));
    if (local && action) { action.dataset.subscriptionEngine = engine; action.disabled = true; }
    sub.appendChild(_smServiceLine(name, _smText('native', {client}), state, action, BRAND_ICONS[engine]));
  }
  if (!local) _smFoot(sub, _smText('localOnly'));
  _smFoot(sub, _smText('useKey'), _smAction(_smText('toApi'), () => _activateSettingsView('api-services')));
  group.appendChild(sub);

  const services = smSection(_smText('providers'), '', ICONS.lock);
  _routeSettingsSection(services, 'api-services');
  services.classList.add('sm-services');
  for (const item of _smApiRows(settings)) {
    const {name, engine, state, clients} = item;
    const detail = state === 'conflict' ? DeskI18n.t('modelServices.conflictDetail')
      : clients ? _smText('legacy', {client:clients}) : engine === 'custom' ? 'Base URL + API Key' : 'API Key';
    const canEdit = local;
    const btnLabel = _smText(canEdit ? 'configure' : 'details');
    const button = _smAction(btnLabel, () => canEdit
      ? _smOpenProviderManager(item, settings, services)
      : _smApiDetail(item, settings));
    const line = _smServiceLine(name, detail, state, button, _smProviderIcon(item.id));
    line.dataset.serviceId = item.id;
    line.dataset.nativeState = state;
    line.dataset.nativeDetail = detail;
    services.appendChild(line);
  }
  const review = globalThis.webkit?.messageHandlers?.modelReview;
  if (local && review?.postMessage) {
    _smFoot(services, '', _smAction(DeskI18n.t('modelServices.inspect'), () => review.postMessage('review-v1')));
  }
  group.appendChild(services);
  _smLoadManagedSummary(services);
  const enterprise = smSection(_smText('enterpriseTitle'), '', ICONS.lock);
  _routeSettingsSection(enterprise, 'enterprise-services');
  enterprise.classList.add('sm-services', 'sm-enterprise');
  if (!local) _smFoot(enterprise, _smText('localOnly'));
  group.appendChild(enterprise);
  // 原生引擎自带的账号不推断为某一厂商的订阅或 API 计费方式。
  if (local) {
    const native = smSection(_smText('external'), _smText('externalHint'), ICONS.terminal);
    _routeSettingsSection(native, 'subscriptions'); native.classList.add('sm-services');
    for (const [engine, name] of [['pi','Pi'],['freehand','Freehand']]) {
      if (!settings[engine] || settings[engine].supported === false) continue;
      const info = settings[engine];
      const state = info.installed === false ? 'absent' : info.unknown ? 'uncertain' : info.logged_in ? 'record' : 'signedOut';
      const action = _smAction(_smText('nativeManage'), () => _smLogin(engine, name));
      action.dataset.subscriptionEngine = engine; action.disabled = true;
      native.appendChild(_smServiceLine(name, _smText(engine + 'Note'), state, action, BRAND_ICONS[engine]));
    }
    group.appendChild(native);
  }
}

function _smEngineNames(engines) {
  return engines.map(e => _SM_ENGINE_LABELS[e] || e).join(DeskI18n.locale === 'en' ? ', ' : '、');
}

function _smDisclosureSummary(text) {
  const heading = document.createElement('summary');
  heading.className = 'sm-disclosure-summary';
  const label = document.createElement('span'); label.textContent = text;
  const arrow = document.createElement('span');
  arrow.className = 'ui-arrow-icon';
  arrow.setAttribute('aria-hidden', 'true');
  heading.append(label, arrow);
  return heading;
}

// Enterprise catalogs are projections of native providers, never API connections.
// A normal settings read must not log in, test a model or modify the account.
async function _smEnterprise(section, refresh = false) {
  if (!_smCanManage() || section.dataset.loading === '1') return;
  const card = section.querySelector('.sm-card');
  section.dataset.loading = '1';
  let unchecked = false;
  card.setAttribute('aria-busy', 'true');
  const live = document.createElement('div'); live.className = 'sm-service-foot';
  live.setAttribute('role', 'status');
  live.textContent = _smText('checking');
  card.replaceChildren(live);
  try {
    const data = refresh ? await api('/workbench/model-services/enterprise/refresh', {
      method:'POST', headers:{'X-Caroline-Settings':'1'}, timeout:16000,
    }) : await api('/workbench/model-services/catalog', {timeout:8000});
    if (!section.isConnected) return;
    if (!Array.isArray(data?.enterprise)) throw new Error('enterprise catalog unavailable');
    // A new installation has no catalog yet. Check once instead of asking for a click.
    unchecked = !refresh && data.enterprise.some(row => row.status === 'unchecked');
    if (unchecked) return;
    card.replaceChildren();
    if (!data.enterprise.length) {
      _smFoot(section, _smText('enterpriseEmpty'));
      return;
    }
    for (const row of data.enterprise) {
      const detail = _smText('enterpriseVia', {client:row.auth,
        engines:_smEngineNames(row.engines)});
      const line = _smServiceLine(row.name, detail, 'enterprise_' + row.status, null, ICONS.lock);
      line.dataset.enterpriseProvider = row.provider;
      const status = line.querySelector('.sm-service-status');
      status.setAttribute('role', 'status');
      if (row.checked_at) {
        const checked = document.createElement('small');
        checked.textContent = _smText('enterpriseTime', {time:new Date(row.checked_at * 1000).toLocaleString()});
        line.querySelector('.sm-service-copy').appendChild(checked);
      }
      section.appendChild(line);
      if (row.models.length) {
        const details = document.createElement('details'); details.className = 'sm-enterprise-models';
        const heading = _smDisclosureSummary(_smText('enterpriseCount', {n:row.models.length}));
        const list = document.createElement('ul');
        for (const name of row.models) {
          const item = document.createElement('li'); item.textContent = name; list.appendChild(item);
        }
        details.append(heading, list); section.appendChild(details);
      }
      if (['no_pi','missing','login','denied','unavailable'].includes(row.status)) {
        _smFoot(section, row.help?.[DeskI18n.locale.startsWith('en') ? 'en' : 'zh']
          || _smText('enterpriseHelp_' + row.status, {client:row.auth}));
      }
    }
    _smFoot(section, _smText('enterpriseHint'),
      _smAction(_smText('enterpriseRefresh'), () => _smEnterprise(section, true)));
  } catch (err) {
    if (!section.isConnected) return;
    card.replaceChildren();
    _smFoot(section, _smText(err?.status === 409 ? 'enterpriseBusy' : 'enterpriseFailure'),
      _smAction(_smText('refresh'), () => _smEnterprise(section)));
  } finally {
    card.removeAttribute('aria-busy'); delete section.dataset.loading;
    if (unchecked && section.isConnected) await _smEnterprise(section, true);
  }
}

async function _smLoadManagedSummary(section) {
  // Ignore a slower initial read if a save has already requested a newer summary.
  const request = section._managedSummaryRequest = Symbol();
  let data;
  try { data = await api('/workbench/model-services/catalog', {timeout: 8000}); }
  catch { data = null; }
  if (!section.isConnected || request !== section._managedSummaryRequest) return;
  if (!data?.providers) {
    for (const status of section.querySelectorAll('[data-service-id] .sm-service-status')) {
      if (status.dataset.state === 'conflict') continue;
      status.dataset.state = 'uncertain'; status.textContent = _smText('uncertain');
    }
    return;
  }
  for (const old of section.querySelectorAll('[data-import-note]')) old.remove();
  for (const entry of data.native_imports || []) {
    if (entry.state === 'removed') continue;
    const note = document.createElement('div'); note.className = 'sm-service-foot';
    note.dataset.importNote = entry.state;
    note.textContent = _smText('import_' + entry.state, {client: _smSourceLabel(entry.source)});
    section.appendChild(note);
  }
  for (const row of section.querySelectorAll('[data-service-id]')) {
    const {serviceId, nativeState, nativeDetail} = row.dataset;
    if (nativeState === 'conflict') continue;
    const info = data.providers[serviceId];
    const status = row.querySelector('.sm-service-status');
    const note = row.querySelector('.sm-service-copy small');
    const count = info?.connections || 0;
    const paused = info?.paused || 0;
    if (count || paused) {
      note.textContent = serviceId === 'custom' ? 'Base URL + API Key' : 'API Key';
      status.dataset.state = count ? 'managed' : 'paused';
      status.textContent = !count ? _smText('paused') : count + paused === 1
        ? _smText('configured') : _smText('managedCount', {count:count + paused});
    } else {
      note.textContent = nativeDetail;
      status.dataset.state = info ? nativeState : 'uncertain';
      status.textContent = _smText(status.dataset.state);
    }
  }
}

function _smShowDetail(dialog) {
  dialog.appendChild(_smAction(DeskI18n.t('common.close'), () => dialog.close()));
  dialog.onclose = () => dialog.remove();
  document.body.appendChild(dialog); dialog.showModal();
}

function _smDetail(name) {
  const dialog = document.createElement('dialog'); dialog.className = 'sm-api-detail';
  dialog.setAttribute('aria-label', name);
  const add = (tag, text) => {
    const node = document.createElement(tag); node.textContent = text; dialog.appendChild(node); return node;
  };
  add('h2', name);
  return {dialog, add};
}

function _smApiDetail(item, settings) {
  const {dialog, add} = _smDetail(item.name);
  add('p', item.state === 'conflict' ? DeskI18n.t('modelServices.conflictDetail') : _smText('localOnly'));
  if (item.clients) add('small', _smText('legacy', {client:item.clients}));
  if (_smCanManage() && settings.pi?.logged_in !== undefined && item.engine !== 'custom') {
    add('small', _smText('piNote'));
    dialog.appendChild(_smAction(_smText('openPi'), () => { dialog.close(); return _smLogin('pi','Pi'); }));
  }
  _smShowDetail(dialog);
}

const _smUpdateState = new Map();

const _SM_PROTOCOL_LABELS = {
  responses: 'Responses API',
  chat_completions: 'Chat Completions',
  anthropic_messages: 'Anthropic Messages',
  google_generative_ai: 'Google Gemini API',
};
const _SM_ENGINE_LABELS = {codex: 'Codex', claude: 'Claude Code', pi: 'Pi', freehand: 'Freehand'};
const _SM_ENGINE_PROTOCOL = {codex:'responses', claude:'anthropic_messages'};

function _smEngineChecks(engines, checked) {
  const group = document.createElement('fieldset'); group.className = 'sm-pm-engines';
  const legend = document.createElement('legend'); legend.textContent = _smText('enginesLabel');
  const wrap = document.createElement('div'); wrap.className = 'sm-pm-checks';
  const inputs = engines.map(engine => {
    const label = document.createElement('label');
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = engine;
    cb.checked = checked.includes(engine);
    label.append(cb, document.createTextNode(_SM_ENGINE_LABELS[engine] || engine));
    wrap.appendChild(label);
    return cb;
  });
  group.append(legend, wrap);
  return {group, inputs, selected: () => inputs.filter(c => c.checked && !c.disabled).map(c => c.value)};
}

function _smOpId(prefix) {
  return prefix + '_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 10);
}

function _smSourceLabel(source) {
  return source === 'claude' ? 'Claude Code' : source === 'codex' ? 'Codex' : '';
}

// A catalog preview is read-only. Never send partial keys on input or blur.
function _smModelPicker(host, request, initial = []) {
  function node(tag, cls) {
    const el = document.createElement(tag); el.className = cls || ''; return el;
  }
  const box = node('div', 'sm-pm-picker'), bar = node('div', 'sm-pm-tools');
  const message = node('span'); message.setAttribute('role', 'status');
  const panel = node('div', 'sm-pm-options'); panel.hidden = true;
  const search = node('input'); search.type = 'search';
  search.placeholder = _smText('modelSearch'); search.setAttribute('aria-label', search.placeholder);
  search.onkeydown = e => { if (e.key === 'Enter') e.preventDefault(); };
  const list = node('div', 'sm-pm-results');
  const custom = node('label', 'sm-pm-field'); custom.hidden = true;
  const ids = node('input'); ids.type = 'text'; ids.autocomplete = 'off'; ids.spellcheck = false;
  custom.append(document.createTextNode(_smText('modelsLabel')), ids);
  let generation = 0, available = [], selected = new Set(initial), loaded = false, pending = false;
  const visible = () => available.filter(m => m.toLowerCase().includes(search.value.trim().toLowerCase()));
  const count = () => { message.textContent = _smText('modelCount', {n:selected.size, total:available.length}); };
  function render() {
    const fragment = document.createDocumentFragment();
    for (const id of visible()) {
      const line = node('label'), cb = node('input');
      cb.type = 'checkbox'; cb.checked = selected.has(id);
      cb.onchange = () => { if (cb.checked) selected.add(id); else selected.delete(id); count(); };
      line.append(cb, document.createTextNode(id)); fragment.appendChild(line);
    }
    if (!fragment.childNodes.length) fragment.appendChild(document.createTextNode(_smText('modelNoMatch')));
    list.replaceChildren(fragment); count();
  }
  search.oninput = render;
  const tools = node('div', 'sm-pm-tools');
  tools.append(_smAction(_smText('modelAll'), () => { for (const id of visible()) selected.add(id); render(); }),
    _smAction(_smText('modelNone'), () => { for (const id of visible()) selected.delete(id); render(); }));
  panel.append(search, tools, list);
  async function fetchModels() {
    if (pending) return false;
    const payload = request();
    if (!payload) return false;
    const current = ++generation;
    pending = true; message.textContent = _smText('loadingModels');
    try {
      const res = await api('/workbench/model-services/discover', {method:'POST', timeout:14000,
        headers:{'Content-Type':'application/json','X-Caroline-Settings':'1'},body:JSON.stringify(payload)});
      if (current !== generation || !host.isConnected) return false;
      if (!res?.ok || !res.models?.length) {
        const key = res?.status === 401 || res?.status === 403 ? 'catalogAuth' : res?.status === 429 ? 'catalogLimit'
          : res?.category === 'empty_catalog' ? 'catalogEmpty' : 'catalogError';
        message.textContent = _smText(key); return false;
      }
      // Never silently drop existing selections or enable new models on refresh.
      if (!loaded && !initial.length) selected = new Set(res.models);
      available = [...new Set([...res.models, ...selected])];
      loaded = true; custom.hidden = true; panel.hidden = false; search.value = '';
      refresh.textContent = _smText('refreshModels'); render(); return true;
    } catch (err) {
      if (current === generation) message.textContent = err?.detail || _smText('catalogError');
      return false;
    } finally { if (current === generation) pending = false; }
  }
  const refresh = _smAction(_smText('chooseModels'), fetchModels);
  const manual = _smAction(_smText('manualModels'), () => {
    if (pending) return;
    if (custom.hidden) {
      ids.value = [...selected].join(', '); custom.hidden = false; panel.hidden = true; ids.focus();
    } else { custom.hidden = true; panel.hidden = !loaded; }
  });
  bar.append(refresh, manual); box.append(bar, message, panel, custom); host.appendChild(box);
  function reset(manualOnly = false) {
    generation++; loaded = pending = false; available = []; selected = new Set(initial);
    ids.value = ''; search.value = ''; list.replaceChildren(); message.textContent = '';
    refresh.textContent = _smText('chooseModels'); bar.hidden = manualOnly;
    panel.hidden = true; custom.hidden = !manualOnly;
  }
  return {reset, fetchModels, async read() {
    if (pending) return null;
    if (!custom.hidden) return ids.value.split(/[,，\n]/).map(s => s.trim()).filter(Boolean);
    if (!loaded && !(await fetchModels())) return null;
    return [...selected];
  }};
}

async function _smOpenProviderManager(item, settings, servicesSection) {
  if (!_smCanManage()) return _smApiDetail(item, settings);
  const dialog = document.createElement('dialog');
  dialog.className = 'sm-api-detail sm-provider-dialog';
  dialog.setAttribute('aria-label', item.name);

  const head = document.createElement('div');
  head.className = 'sm-pm-head';
  const brand = document.createElement('span');
  brand.className = 'sm-engine-entry-brand';
  brand.innerHTML = _smProviderIcon(item.id);
  const h2 = document.createElement('h2'); h2.textContent = item.name;
  head.append(brand, h2);

  const listBox = document.createElement('div'); listBox.className = 'sm-pm-list';
  const formBox = document.createElement('form'); formBox.className = 'sm-pm-form';
  const notice = document.createElement('p'); notice.className = 'sm-pm-notice'; notice.setAttribute('role', 'status');
  const foot = document.createElement('div'); foot.className = 'sm-pm-foot';
  const cancel = _smAction(_smText('cancel'), () => dialog.close());
  foot.appendChild(cancel);
  dialog.oncancel = ev => { if (cancel.disabled) ev.preventDefault(); };
  dialog.append(head, listBox, formBox, notice, foot);

  let template = null;
  const headers = {'Content-Type': 'application/json', 'X-Caroline-Settings': '1'};

  async function reload() {
    notice.textContent = '';
    let data;
    try {
      data = await api('/workbench/model-services/connections?service_id=' + encodeURIComponent(item.id), {timeout: 8000});
    } catch (err) {
      notice.textContent = err?.detail || _smText('unknownOutcome');
      return;
    }
    template = data?.templates?.[item.id] || null;
    renderList(data?.connections || []);
    const reviews = data.gateway_reviews || [];
    if (template && (!formBox.childElementCount || formBox.dataset.reviewCount !== String(reviews.length))) {
      formBox.replaceChildren();
      formBox.dataset.reviewCount = String(reviews.length);
      renderForm(template, reviews);
    }
    if (servicesSection) _smLoadManagedSummary(servicesSection);
  }

  function renderList(connections) {
    listBox.replaceChildren();
    if (!connections.length) {
      listBox.hidden = true;
      return;
    }
    listBox.hidden = false;
    for (const conn of connections) {
      const card = document.createElement('div'); card.className = 'sm-pm-item';
      const top = document.createElement('div'); top.className = 'sm-pm-item-top';
      const nameEl = document.createElement('strong'); nameEl.textContent = conn.alias;
      const badge = document.createElement('span'); badge.className = 'sm-pm-badge';
      badge.dataset.status = conn.status;
      badge.textContent = _smText(conn.status === 'active' ? 'active' : 'paused');
      top.append(nameEl, badge);

      const meta = document.createElement('small'); meta.className = 'sm-pm-meta';
      const engText = _smEngineNames(conn.engines || []);
      const protocols = new Set((conn.engines || []).map(e => template?.engine_protocols?.[e] || conn.protocol));
      const parts = [_smText('sharedEngines', {engines: engText}),
        [...protocols].map(p => _SM_PROTOCOL_LABELS[p] || p).join(' / ')];
      if (conn.native_source) parts.unshift(_smText('importSource', {client:_smSourceLabel(conn.native_source)}));
      if (conn.models?.length) parts.push(conn.models.length <= 3 ? conn.models.join(', ')
        : _smText('savedModels', {n:conn.models.length}));
      if (item.id === 'custom' && conn.base_url) parts.push(conn.base_url);
      meta.textContent = parts.join(' · ');

      const actions = document.createElement('div'); actions.className = 'sm-pm-actions';
      const rename = _smAction(_smText('rename'), async () => {
        const alias = prompt(_smText('renamePrompt'), conn.alias)?.trim();
        if (!alias || alias === conn.alias) return;
        try {
          await api('/workbench/model-services/connections', {method:'PATCH', headers,
            body:JSON.stringify({connection_id:conn.connection_id, expected_revision:conn.revision,
              alias, operation_id:_smOpId('name')})});
          await reload();
        } catch (err) { notice.textContent = err?.detail || _smText('unknownOutcome'); }
      });
      const verifyBtn = _smAction(_smText('verify'), async () => {
        notice.textContent = _smText('verifying');
        try {
          const res = await api('/workbench/model-services/verify', {
            method: 'POST', headers, timeout: 15000,
            body: JSON.stringify({connection_id: conn.connection_id}),
          });
          if (res.ok) await reload();
          notice.textContent = res.ok
            ? _smText('verifyOk', {count: res.model_count || 0})
            : _smText('verifyFail', {category: res.category || 'error'});
        } catch (err) {
          notice.textContent = err?.detail || _smText('unknownOutcome');
        }
      });
      const toggleStatus = conn.status === 'active' ? 'paused' : 'active';
      const toggleBtn = _smAction(_smText(conn.status === 'active' ? 'pause' : 'resume'), async () => {
        try {
          await api('/workbench/model-services/connections', {
            method: 'PATCH', headers,
            body: JSON.stringify({
              connection_id: conn.connection_id,
              expected_revision: conn.revision,
              status: toggleStatus,
              operation_id: _smOpId('st'),
            }),
          });
          await reload();
        } catch (err) {
          notice.textContent = err?.detail || _smText('unknownOutcome');
        }
      });
      const rotateBtn = _smAction(_smText('rotateKey'), async () => {
        const nextKey = prompt(_smText('newSecretPrompt'));
        if (!nextKey || !nextKey.trim()) return;
        try {
          await api('/workbench/model-services/connections', {
            method: 'PATCH', headers,
            body: JSON.stringify({
              connection_id: conn.connection_id,
              expected_revision: conn.revision,
              secret: nextKey.trim(),
              operation_id: _smOpId('rot'),
            }),
          });
          await reload();
        } catch (err) {
          notice.textContent = err?.detail || _smText('unknownOutcome');
        }
      });
      const delBtn = _smAction(_smText('remove'), async () => {
        if (!confirm(_smText(conn.native_source ? 'importRemove' : 'removeConfirm', {alias: conn.alias}))) return;
        try {
          await api('/workbench/model-services/connections', {
            method: 'DELETE', headers,
            body: JSON.stringify({
              connection_id: conn.connection_id,
              expected_revision: conn.revision,
              operation_id: _smOpId('del'),
            }),
          });
          await reload();
        } catch (err) {
          notice.textContent = err?.detail || _smText('unknownOutcome');
        }
      });
      card.append(top, meta);
      const missing = !conn.models?.length;
      const edit = document.createElement('form'); edit.className = 'sm-pm-editor'; edit.hidden = !missing;
      const picker = _smModelPicker(edit, () => ({connection_id:conn.connection_id,
        expected_revision:conn.revision}), conn.models || []);
      const save = document.createElement('button'); save.className = 'sm-link-btn'; save.type = 'submit';
      save.textContent = _smText(missing ? 'importEnable' : 'saveModels');
      edit.appendChild(save);
      edit.onsubmit = async e => {
        e.preventDefault();
        if (save.disabled) return;
        save.disabled = true; notice.textContent = '';
        const models = await picker.read();
        if (!models?.length) {
          if (models) notice.textContent = _smText('chooseOne');
          save.disabled = false; return;
        }
        if (!edit.isConnected || edit.hidden) { save.disabled = false; return; }
        if (!missing && models.length === conn.models.length && models.every(m => conn.models.includes(m))) {
          edit.hidden = true; save.disabled = false; return;
        }
        try {
          await api('/workbench/model-services/connections', {method:'PATCH', headers,
            body:JSON.stringify({connection_id:conn.connection_id, expected_revision:conn.revision,
              ...(missing ? {status:'active'} : {}), models, operation_id:_smOpId('models')})});
          await reload();
        } catch (err) {
          notice.textContent = err?.detail || _smText('unknownOutcome');
          if (err?.status >= 400 && err?.status < 500) save.disabled = false;
        }
      };
      let grants;
      if (!missing) actions.append(_smAction(_smText('manageModels'), async () => {
        edit.hidden = !edit.hidden;
        if (!edit.hidden) {
          if (grants) grants.hidden = true;
          await picker.fetchModels();
        }
      }), verifyBtn, toggleBtn);
      // Edit grants without fetching the catalog or resubmitting a secret.
      // Keep the saved protocol and model list fixed for this operation.
      if (!missing && template) {
        const compatible = template.engines.filter(e => !_SM_ENGINE_PROTOCOL[e]
          || _SM_ENGINE_PROTOCOL[e] === (template.engine_protocols?.[e] || conn.protocol));
        const access = _smEngineChecks(compatible, conn.engines);
        grants = document.createElement('form'); grants.className = 'sm-pm-access'; grants.hidden = true;
        const apply = document.createElement('button'); apply.type = 'submit';
        apply.className = 'sm-link-btn'; apply.textContent = _smText('save');
        const warning = document.createElement('small'); warning.textContent = _smText('grantChange');
        grants.append(access.group, warning, apply);
        grants.onsubmit = async ev => {
          ev.preventDefault();
          if (apply.disabled) return;
          const engines = access.selected();
          if (!engines.length) { notice.textContent = _smText('chooseEngine'); return; }
          if (engines.length === conn.engines.length && engines.every(e => conn.engines.includes(e))) {
            grants.hidden = true; return;
          }
          apply.disabled = true; notice.textContent = '';
          try {
            await api('/workbench/model-services/connections', {method:'PATCH', headers,
              body:JSON.stringify({connection_id:conn.connection_id, expected_revision:conn.revision,
                engines, operation_id:_smOpId('access')})});
            await reload();
          } catch (err) {
            notice.textContent = err?.detail || _smText('unknownOutcome');
            if (err?.status >= 400 && err.status < 500) apply.disabled = false;
          }
        };
        actions.append(_smAction(_smText('manageEngines'), () => {
          grants.hidden = !grants.hidden;
          if (!grants.hidden) edit.hidden = true;
        }));
      }
      actions.append(rename, rotateBtn, delBtn);
      card.append(actions, edit);
      if (grants) card.appendChild(grants);
      listBox.appendChild(card);
    }
  }

  function renderForm(tpl, reviews) {
    const field = (labelText, control, parent = formBox) => {
      const wrap = document.createElement('label'); wrap.className = 'sm-pm-field';
      const span = document.createElement('span'); span.textContent = labelText;
      wrap.append(span, control);
      parent.appendChild(wrap);
      return control;
    };

    let urlInput = null;
    if (item.id === 'custom') {
      urlInput = field(_smText('baseUrlLabel'), Object.assign(document.createElement('input'), {
        type: 'url', required: true, autocomplete: 'off',
        placeholder: 'https://gateway.example.com/v1',
      }));
    }

    let source;
    if (reviews.length && urlInput) {
      source = document.createElement('select');
      source.append(new Option(_smText('importNew'), ''));
      for (const r of reviews) source.append(new Option(_smText('importUse', {client:_smSourceLabel(r.source)}), r.source));
      field(_smText('importChoice'), source);
    }
    const secretInput = Object.assign(document.createElement('input'), {
      type: 'password', required: true, autocomplete: 'off', spellcheck: false,
    });
    const secretField = document.createElement('div'); secretField.className = 'sm-pm-field';
    const secretLabel = document.createElement('label'); secretLabel.textContent = _smText('secretLabel');
    secretLabel.htmlFor = secretInput.id = 'sm-pm-secret-' + _smOpId('field');
    secretField.append(secretLabel, smSecretControl(secretInput));
    formBox.appendChild(secretField);

    const advanced = document.createElement('details'); advanced.className = 'sm-pm-advanced';
    advanced.appendChild(_smDisclosureSummary(_smText('advanced'))); advanced.open = !!urlInput;
    const protoSelect = document.createElement('select');
    for (const proto of tpl.protocols || []) {
      const opt = document.createElement('option');
      opt.value = proto; opt.textContent = _SM_PROTOCOL_LABELS[proto] || proto;
      protoSelect.appendChild(opt);
    }
    field(_smText('protocolLabel'), protoSelect, advanced);

    const access = _smEngineChecks(tpl.engines, tpl.engines);
    advanced.appendChild(access.group);
    // A protocol-specific engine can switch a compatible template's protocol.
    // Remember explicit opt-outs, not automatic deselection on a switch.
    const switches = [];
    for (const input of access.inputs) {
      const protocol = _SM_ENGINE_PROTOCOL[input.value];
      if (!protocol || tpl.engine_protocols?.[input.value] === protocol) continue;
      const note = document.createElement('small'); note.className = 'sm-pm-hint';
      note.textContent = _smText(input.value === 'claude' ? 'claudeSwitch' : 'codexSwitch');
      note.id = _smOpId('protocol'); input.setAttribute('aria-describedby', note.id);
      access.group.appendChild(note);
      input.disabled = !tpl.protocols.includes(protocol);
      switches.push({input, protocol, note, wanted:true});
    }
    if (!tpl.engines.includes('claude')) {
      const note = document.createElement('small'); note.className = 'sm-pm-hint';
      note.textContent = _smText('claudeProtocol'); access.group.appendChild(note);
    }
    const syncEngines = () => {
      for (const {input, protocol, note, wanted} of switches) {
        input.checked = !input.disabled && wanted && protoSelect.value === protocol;
        note.hidden = input.disabled || protoSelect.value === protocol;
      }
    };
    syncEngines();
    const hint = document.createElement('small'); hint.className = 'sm-pm-hint';
    formBox.appendChild(hint);
    const updateHint = () => {
      const names = _smEngineNames(access.selected());
      hint.textContent = _smText(source?.value ? 'importMatch' : 'autoModels', {engines:names || '—'});
    };
    updateHint();
    // Discovery and saving use exactly the same endpoint and provider, including
    // when the native gateway mode disables the write-only API key field.
    function connectionFields() {
      const payload = {service_id:item.id, protocol:protoSelect.value};
      if (urlInput) payload.base_url = urlInput.value.trim();
      if (source?.value) {
        payload.native_import = true; payload.source = source.value;
        payload.preview = reviews.find(r => r.source === source.value)?.preview;
      } else payload.secret = secretInput.value.trim();
      return payload;
    }
    const picker = _smModelPicker(formBox, () => {
      if (!formBox.reportValidity() || source?.value) return null;
      return connectionFields();
    });
    const invalidate = () => { picker.reset(!!source?.value); notice.textContent = ''; };
    secretInput.oninput = invalidate;
    if (urlInput) urlInput.oninput = invalidate;
    // Chat Completions and Responses share the same /models endpoint. Preserve
    // the user's selection when switching between them, not across providers.
    let previousProtocol = protoSelect.value;
    const changeProtocol = () => {
      const sameCatalog = [previousProtocol, protoSelect.value].every(p =>
        p === 'chat_completions' || p === 'responses');
      previousProtocol = protoSelect.value;
      syncEngines(); updateHint();
      if (!sameCatalog) invalidate();
    };
    protoSelect.onchange = changeProtocol;
    access.group.onchange = ev => {
      const choice = switches.find(s => s.input === ev.target);
      if (choice) {
        choice.wanted = choice.input.checked;
        if (choice.wanted && !choice.input.disabled && protoSelect.value !== choice.protocol) {
          protoSelect.value = choice.protocol; changeProtocol(); return;
        }
      }
      updateHint();
    };
    const remoteLbl = document.createElement('label'); remoteLbl.className = 'sm-pm-inline';
    const remoteCb = document.createElement('input'); remoteCb.type = 'checkbox';
    remoteLbl.append(remoteCb, document.createTextNode(_smText('remoteAllow')));
    advanced.appendChild(remoteLbl); formBox.appendChild(advanced);

    const submit = document.createElement('button');
    submit.type = 'submit'; submit.className = 'sm-link-btn sm-pm-submit';
    submit.textContent = _smText('save');
    foot.replaceChildren(cancel, submit);
    formBox.append(notice, foot);

    if (source) source.onchange = () => {
      const importing = !!source.value;
      secretInput.value = ''; secretInput.disabled = importing; secretInput.required = !importing;
      secretField.hidden = importing; secretField.style.display = importing ? 'none' : '';
      remoteCb.checked = false; remoteCb.disabled = importing;
      invalidate();
      if (importing) {
        protoSelect.value = source.value === 'codex' ? 'responses' : 'anthropic_messages';
        changeProtocol();
      }
      updateHint();
    };

    formBox.onsubmit = async (ev) => {
      ev.preventDefault();
      if (submit.disabled) return;
      const engines = access.selected();
      if (!engines.length) { advanced.open = true; notice.textContent = _smText('chooseEngine'); return; }
      const previous = submit.textContent;
      submit.disabled = true; notice.textContent = '';
      const remote = remoteCb.checked;
      const fields = connectionFields();
      const models = await picker.read();
      if (JSON.stringify(fields) !== JSON.stringify(connectionFields()) || remote !== remoteCb.checked
          || engines.join() !== access.selected().join()) {
        submit.disabled = false; return;
      }
      if (!models?.length || !dialog.open || !formBox.contains(submit)) {
        if (models && !models.length) notice.textContent = _smText('chooseOne');
        submit.disabled = false; return;
      }
      if (source?.value && !confirm(_smText('importConfirm', {client:_smSourceLabel(source.value),
          engines:_smEngineNames(engines)}))) {
        submit.disabled = false; return;
      }
      // Cancelling a catalog lookup is safe. Once the write starts, closing
      // must not imply that the server cancelled the operation.
      cancel.disabled = true;
      formBox.inert = listBox.inert = true;
      submit.textContent = _smText('saving');
      try {
        const payload = {...fields, engines, models, remote_allowed:remote, operation_id:_smOpId('add')};
        const saved = await api('/workbench/model-services/connections', {
          method: 'POST', headers, body: JSON.stringify(payload),
        });
        if (!saved?.connection_id) throw new Error('Missing connection receipt');
      } catch (err) {
        notice.textContent = err?.detail || _smText('unknownOutcome');
        if (err?.status >= 400 && err?.status < 500) submit.disabled = false;
        submit.textContent = previous;
        return;
      } finally {
        cancel.disabled = false;
        formBox.inert = listBox.inert = false;
      }
      secretInput.value = '';
      dialog.close();
      if (servicesSection) _smLoadManagedSummary(servicesSection);
    };
  }

  dialog.onclose = () => dialog.remove();
  document.body.appendChild(dialog);
  dialog.showModal();
  await reload();
}
async function _smUpdate(engine, title, button) {
  if (!_smCanManage() || _smUpdateState.has(engine) || !confirm(_smText('updateAsk',{name:title}))) return;
  _smUpdateState.set(engine, 'updating'); button.textContent = _smText('updating');
  let reply;
  try {
    reply = await api('/workbench/engine-update', {method:'POST', headers:{'content-type':'application/json'},
      body:JSON.stringify({engine}), timeout:620000});
  } catch { /* The operation may be in flight. Do not submit it again. */ }
  if (reply?.unknown || typeof reply?.ok !== 'boolean') {
    _smUpdateState.set(engine, 'unknownOutcome');
    button.textContent = _smText('checkFirst'); alert(_smText('unknownOutcome')); return;
  }
  _smUpdateState.delete(engine); button.textContent = _smText('update');
  alert(DeskI18n.t(reply.ok ? 'ctx.updateSuccess' : 'ctx.updateFailed', {engine:title}));
  if (reply.ok) await _smRefresh();
}

async function _smInventory(host, entries) {
  let rows;
  try { rows = (await api('/workbench/setup', {timeout:20000}))?.groups?.engines?.detail; }
  catch { rows = null; }
  if (!host.isConnected || !entries[0]?.row.isConnected) return;
  const available = Array.isArray(rows);
  for (const {engine, row, title, modal, section} of entries) {
    const info = available && rows.find(item => item.key === engine);
    const known = typeof info?.installed === 'boolean';
    const label = _smText(!known ? 'uncertain' : info.installed ? 'installed' : 'absent');
    row.dataset.settingsReady = known ? String(info.installed) : 'unknown';
    const state = row.querySelector('.sm-engine-entry-state');
    state.classList.toggle('ready', !!info?.installed);
    state.querySelector('span').textContent = label;
    row.querySelector('.sm-engine-entry-action').textContent = _smText(known && !info.installed && _smCanManage() ? 'install' : 'details');
    modal.querySelector('.sm-engine-dialog-copy p').textContent = label;
    const controls = section.querySelector('.sm-engine-controls'); controls.replaceChildren();
    if (!known) controls.appendChild(_smAction(_smText('refresh'), () => { _closeSettingsEngineDialog(); return _smInventory(host, entries); }));
    else if (!_smCanManage()) controls.textContent = _smText('localOnly');
    else if (!info.installed) {
      if (info.install) controls.appendChild(_smAction(_smText('install'), () => {
        _closeSettingsEngineDialog(); return openSetupGuide({card:'engines', installEngine:engine});
      }));
      else controls.textContent = _smText('manual');
    } else if (['claude', 'codex', 'pi'].includes(engine)) {
      const update = _smAction(_smText(_smUpdateState.has(engine) ? 'checkFirst' : 'update'), () => _smUpdate(engine, title, update));
      update.disabled = _smUpdateState.has(engine); controls.appendChild(update);
    } else controls.textContent = _smText('manual');
    const login = host.querySelector(`[data-subscription-engine="${engine}"]`);
    if (login) login.disabled = !known;
    if (login && known && !info.installed) {
      login.textContent = _smText('toEngines'); login.onclick = () => _activateSettingsView('engines');
      login.parentElement.querySelector('.sm-service-status').textContent = label;
    }
  }
  if (_smActiveView === 'engines') _smInstalledCount(host);
}

function _smInstalledCount(host) {
  const rows = [...host.querySelectorAll('.sm-engine-entry')];
  const head = host.querySelector('.sm-view-state');
  if (rows.length && rows.every(r => r.dataset.settingsReady !== 'unknown')) {
    DeskI18n.bind(head, 'connections.count', {count:rows.filter(r=>r.dataset.settingsReady==='true').length});
  } else { head.removeAttribute('data-desk-i18n'); head.textContent = ''; }
}

function _routeSettingsSection(section, view, meta) {
  section.dataset.settingsView = view;
  if (!meta) return section;
  if (meta.engine) section.dataset.settingsEngine = meta.engine;
  if (meta.summary) section.dataset.settingsSummary = meta.summary;
  if (meta.state) section.dataset.settingsState = meta.state;
  section.dataset.settingsReady = meta.ready ? "true" : "false";
  return section;
}

function _finishSettingsCenter(host, settings) {
  const engineSections = [...host.querySelectorAll('.sm-section[data-settings-view="engines"]')];

  const viewHead = document.createElement("header");
  viewHead.className = "sm-view-head";
  viewHead.innerHTML = '<div><h1></h1><p></p></div>'
    + '<span class="sm-view-state"></span>';

  host.prepend(viewHead);

  const engineGroup = engineSections[0]?.closest(".sm-group");
  if (engineGroup) {
    const overview = document.createElement("section");
    overview.className = "sm-section sm-engine-overview";
    overview.dataset.settingsView = "engines";
    overview.innerHTML = '<div class="sm-engine-list-head"><h2></h2><p></p></div>';
    const entries = [];
    DeskI18n.bind(overview.querySelector("h2"), "engines.list");
    DeskI18n.bind(overview.querySelector("p"), "engines.listHint");
    const list = document.createElement("div");
    list.className = "sm-engine-list";
    for (const section of engineSections) {
      const title = section.querySelector(".sm-title")?.textContent.trim() || DeskI18n.tx("引擎");
      const icon = section.querySelector(".sm-title-ic")?.innerHTML || "";
      const engine = section.dataset.settingsEngine;
      const summary = _smText('engine.' + engine);
      const state = _smText('checking');
      const actionLabel = _smText('details');
      const controls = document.createElement('div'); controls.className = 'sm-engine-controls';
      controls.textContent = state;
      section.appendChild(controls);
      const row = document.createElement("button"); row.type = "button";
      row.className = "sm-engine-entry";
      row.dataset.settingsReady = "unknown";
      row.dataset.settingsEngine = section.dataset.settingsEngine;
      row.innerHTML = `<span class="sm-engine-entry-brand">${icon}</span>`
        + `<span class="sm-engine-entry-copy"><b>${escapeHtml(title)}</b><small>${escapeHtml(summary)}</small></span>`
        + `<span class="sm-engine-entry-state"><span>${escapeHtml(state)}</span></span>`
        + `<span class="sm-engine-entry-action">${actionLabel}</span>`;
      const modal = document.createElement("div");
      modal.className = "nw-modal sm-engine-modal";
      modal.hidden = true;
      modal.innerHTML = `<div class="nw-backdrop"></div><section class="nw-box sm-engine-dialog" role="dialog" aria-modal="true" aria-label="${escapeHtml(title)}配置">`
        + `<header class="sm-engine-dialog-head"><span class="sm-engine-dialog-brand">${icon}</span>`
        + `<span class="sm-engine-dialog-copy"><h2>${escapeHtml(title)}</h2><p>${DeskI18n.txh(summary)} · ${DeskI18n.txh(state)}</p></span>`
        + '<button class="sm-engine-dialog-close" type="button" aria-label="关闭">×</button></header>'
        + '<div class="sm-engine-dialog-body"></div></section>';
      DeskI18n.bind(modal.querySelector(".sm-engine-dialog"), "engines.dialog", {name: title}, "aria-label", title + "配置");
      DeskI18n.bind(modal.querySelector(".sm-engine-dialog-close"), "common.close", {}, "aria-label");
      section.classList.add("sm-engine-config");
      modal.querySelector(".sm-engine-dialog-body").appendChild(section);
      modal.querySelector(".nw-backdrop").onclick = _closeSettingsEngineDialog;
      modal.querySelector(".sm-engine-dialog-close").onclick = _closeSettingsEngineDialog;
      document.body.appendChild(modal);
      row.onclick = () => _openSettingsEngineDialog(modal);
      list.appendChild(row);
      entries.push({engine,row,title,modal,section});
    }
    overview.appendChild(list);
    _smInventory(host, entries);
    engineGroup.appendChild(overview);
  }

  host.onclick = (event) => {
    const open = event.target.closest("[data-open-settings-view]");
    if (open) _activateSettingsView(open.dataset.openSettingsView);
  };
  _activateSettingsView(_smActiveView);
}

function _activateSettingsView(view) {
  _smActiveView = view === "model-services" ? "api-services" : view || "engines";
  const host = document.getElementById("sm-host");
  _paintSettingsNav();
  if (!host) return;
  const phoneProvider = globalThis._carolinePhoneSettingsProvider;
  const baseCopy = _SM_VIEW_COPY[_smActiveView] || ["设置", ""];
  const copy = (_smActiveView === "phone" && phoneProvider?.description)
    ? [baseCopy[0], phoneProvider.description] : baseCopy;
  const head = host.querySelector(".sm-view-head");
  if (head) {
    head.querySelector("h1").textContent = copy[0];
    head.querySelector("p").textContent = copy[1];
    DeskI18n.bind(head.querySelector('h1'), 'settings.' + _smActiveView, {}, 'text', copy[0]);
    DeskI18n.bind(head.querySelector('p'), 'settings.' + _smActiveView + '.description', {}, 'text', copy[1]);
    const state = head.querySelector(".sm-view-state");
    if (_smActiveView === "engines") {
      _smInstalledCount(host);
    } else { state.removeAttribute('data-desk-i18n'); state.textContent = ""; }
  }

  host.querySelectorAll("[data-settings-view]").forEach((node) => {
    node.hidden = node.dataset.settingsView !== _smActiveView;
  });
  if (_smActiveView === 'enterprise-services') {
    const enterprise = host.querySelector('.sm-enterprise');
    if (enterprise) _smEnterprise(enterprise);
  }
  const archived = host.querySelector('.sm-archived-section');
  if (archived && _smActiveView === "assistants") renderArchivedAssistantsSection(archived);
  const phone = host.querySelector('.sm-phone-section');
  if (phone) {
    if (_smActiveView === "phone") {
      if (typeof phoneProvider?.render === "function") phoneProvider.render(phone);
      else renderPhoneConnectionSettings(phone);
    } else phone.querySelector('.sm-phone-cards').replaceChildren();
    if (_smActiveView !== "phone" && typeof phoneProvider?.cleanup === "function") phoneProvider.cleanup(phone);
  }
  host.querySelectorAll(".sm-group").forEach((group) => {
    group.hidden = !group.querySelector(".sm-section:not([hidden])");
  });
  const scroller = document.getElementById("sm-settings-scroll");
  if (scroller) scroller.scrollTop = 0;
}

let _phoneQrPromise = null;
function _phoneQrLibrary() {
  if (typeof window.qrcode === "function") return Promise.resolve(window.qrcode);
  if (_phoneQrPromise) return _phoneQrPromise;
  _phoneQrPromise = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/vendor/qrcode.js";
    let settled = false;
    const finish = (error) => {
      if (settled) return;
      settled = true; clearTimeout(timer);
      if (error) { _phoneQrPromise = null; script.remove(); reject(error); }
      else resolve(window.qrcode);
    };
    const timer = setTimeout(() => finish(new Error(DeskI18n.tx("二维码组件加载超时"))), 10000);
    script.onload = () => finish(typeof window.qrcode === "function"
      ? null : new Error(DeskI18n.tx("二维码组件不可用")));
    script.onerror = () => finish(new Error(DeskI18n.tx("二维码组件加载失败")));
    document.head.appendChild(script);
  });
  return _phoneQrPromise;
}

function _phoneSettingsError(card, title, message) {
  // The original file is kept; active pairing entries above stay usable.
  const panel = document.createElement('div');
  panel.className = 'sm-card sm-phone-connection-card';
  panel.innerHTML = '<b>' + title + '</b><p class="sm-prov-line" role="alert"></p>';
  panel.querySelector('p').textContent = message;
  card.prepend(panel);
}

function _phoneLanControls(card, config, section, error) {
  if (!config) { if (error) _phoneSettingsError(card, DeskI18n.txh('局域网连接设置'), error); return; }
  const panel = document.createElement('div');
  panel.className = 'sm-card sm-phone-connection-card sm-phone-lan-settings';
  panel.innerHTML = '<b>' + DeskI18n.txh('局域网连接设置') + '</b>'
    + '<label><input type="checkbox" class="sm-phone-lan-enabled"> ' + DeskI18n.txh('启用可信局域网入口') + '</label>'
    + '<label>' + DeskI18n.txh('本机 IPv4/前缀') + ' <input type="text" class="sm-input sm-phone-lan-interface" list="sm-phone-lan-interfaces" placeholder="192.168.1.10/24" spellcheck="false"></label>'
    + '<datalist id="sm-phone-lan-interfaces"></datalist>'
    + '<p class="sm-prov-line">' + DeskI18n.txh('仅监听所选私有网卡并限制来源网段，访问必须携带令牌。HTTP 不加密，只适用于可信 Wi-Fi；不要做公网端口映射。') + '</p>'
    + '<p class="sm-prov-line">' + DeskI18n.txh('保存后需重启 Caroline；停用也需重启才能撤销监听。不会自动修改防火墙。入口实际生效后显示二维码。') + '</p>'
    + '<button type="button" class="sm-link-btn sm-phone-lan-save">' + DeskI18n.txh('保存局域网设置') + '</button> '
    + '<button type="button" class="sm-link-btn sm-phone-lan-refresh">' + DeskI18n.txh('刷新状态') + '</button>'
    + '<p class="sm-prov-line sm-phone-lan-feedback" role="status" aria-live="polite"></p>'
    + '<div class="sm-phone-lan-switch"></div>';
  card.prepend(panel);
  const enabled = panel.querySelector('.sm-phone-lan-enabled');
  const address = panel.querySelector('.sm-phone-lan-interface');
  const save = panel.querySelector('.sm-phone-lan-save');
  const feedback = panel.querySelector('.sm-phone-lan-feedback');
  for (const value of config.candidates || []) {
    const option = document.createElement('option'); option.value = value;
    panel.querySelector('datalist').appendChild(option);
  }
  const paint = () => {
    enabled.checked = config.enabled;
    address.value = config.interface || ((config.candidates || []).length === 1 ? config.candidates[0] : '');
    enabled.disabled = address.disabled = !config.managed;
    save.disabled = !config.managed || Boolean(section._phoneLanSaveUnknown);
    const legacy = DeskI18n.tx('此入口由 CAROLINE_REMOTE_BIND 管理；请先移除旧配置再使用此设置。');
    // After saving a current address the old failure is pending a restart, not repeated.
    const failed = config.listen_failed && !config.active_missing
      && (config.listen_error === 'bind_failed' || !(config.candidates || []).includes(config.interface));
    feedback.textContent = config.active_missing
      ? DeskI18n.tx('本机地址已变化，局域网入口仍在监听 {address}，手机无法连接。请更新地址并重启 Caroline。', {address: config.active_interface})
        + (config.managed ? '' : ' ' + legacy)
      : failed ? (config.listen_error === 'bind_failed'
        ? DeskI18n.tx('局域网入口未能在 {address} 上开始监听，请查看后端日志。', {address: config.interface})
        : DeskI18n.tx('{address} 已不是本机地址，同一网段内也没有本机地址，局域网入口未开放。', {address: config.interface}))
        + (config.managed ? '' : ' ' + legacy)
      : config.followed_from && config.active_interface
        ? DeskI18n.tx('本机地址已变化，局域网入口已从 {from} 自动改用 {address}，二维码已更新。', {from: config.followed_from, address: config.active_interface})
      : !config.managed ? legacy
      : config.restart_required ? DeskI18n.tx('设置已保存，重启 Caroline 后生效。')
      : config.active_interface ? DeskI18n.tx('局域网入口正在监听：{address}', {address: config.active_interface})
      : config.detection_error ? DeskI18n.tx(config.detection_error) : DeskI18n.tx('局域网入口尚未启用。');
    // Offer this machine's current addresses when the configured one is gone.
    // A different network widens the trusted range, so it needs a save and restart.
    const switcher = panel.querySelector('.sm-phone-lan-switch');
    switcher.replaceChildren();
    const offers = failed || config.active_missing
      ? (config.candidates || []).filter((value) => value !== config.interface) : [];
    for (const value of offers) {
      if (!config.managed) {
        const hint = document.createElement('p'); hint.className = 'sm-prov-line';
        hint.textContent = DeskI18n.tx('可把 CAROLINE_REMOTE_BIND 改为 lan:{address} 后重启 Caroline。', {address: value});
        switcher.appendChild(hint); continue;
      }
      const use = document.createElement('button');
      use.type = 'button'; use.className = 'sm-link-btn sm-phone-lan-use';
      use.textContent = DeskI18n.tx('改用 {address}', {address: value});
      use.disabled = save.disabled;
      use.onclick = () => { enabled.checked = true; address.value = value; save.onclick(); };
      switcher.appendChild(use);
    }
  };
  paint();
  panel.querySelector('.sm-phone-lan-refresh').onclick = () => renderPhoneConnectionSettings(section);
  save.onclick = async () => {
    if (section._phoneSaving || section._phoneLanSaveUnknown) return;
    const nextInterface = address.value.trim();
    if (enabled.checked && !nextInterface) {
      feedback.textContent = DeskI18n.tx('请先选择本机私有 IPv4/前缀。'); return;
    }
    section._phoneSaving = true; save.disabled = true;
    let confirmed = false;
    try {
      const response = await fetch('/workbench/lan', {method: 'PUT', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'}, signal: AbortSignal.timeout(15000),
        body: JSON.stringify({config: {enabled: enabled.checked, interface: nextInterface}, expected_revision: config.revision})});
      const result = await response.json();
      confirmed = result.state !== 'unknown' && response.status < 500;
      if (!response.ok) throw new Error(result.error || DeskI18n.tx('连接设置保存失败。'));
      config = result; paint();
      feedback.textContent = result.restart_required ? DeskI18n.tx('设置已保存，重启 Caroline 后生效。') : DeskI18n.tx('连接设置已保存。');
      if (!result.enabled) card.querySelector('[data-entry="lan"]')?.remove();
    } catch (error) {
      if (!confirmed) section._phoneLanSaveUnknown = true;
      feedback.textContent = !confirmed ? DeskI18n.tx('保存结果未知，请刷新状态核对后再操作。') : error.message;
    } finally {
      section._phoneSaving = false;
      save.disabled = !config.managed || Boolean(section._phoneLanSaveUnknown);
      _phoneResumeRender(section);
    }
  };
}

function _phoneTailscaleControls(card, config, section, error) {
  if (!config) { if (error) _phoneSettingsError(card, DeskI18n.txh('Tailscale 连接设置'), error); return; }
  const panel = document.createElement('div');
  panel.className = 'sm-card sm-phone-connection-card sm-phone-ts-settings';
  panel.innerHTML = '<b>' + DeskI18n.txh('Tailscale 连接设置') + '</b>'
    + '<label><input type="checkbox" class="sm-phone-ts-enabled"> ' + DeskI18n.txh('启用 Tailscale 专用入口') + '</label>'
    + '<label>' + DeskI18n.txh('本机转发端口') + ' <input type="number" class="sm-input sm-phone-ts-port" min="1024" max="65535" step="1"></label>'
    + '<p class="sm-prov-line">' + DeskI18n.txh('只监听本机环回地址；令牌自动生成且不显示。保存后需重启 Caroline，不会自动修改 Tailscale 或开放公网。') + '</p>'
    + '<p class="sm-prov-line">' + DeskI18n.txh('电脑和手机需安装 Tailscale 并登录同一账号。入口生效后按下方命令配置 Serve，再刷新状态获取二维码。') + '</p>'
    + '<button type="button" class="sm-link-btn sm-phone-ts-save">' + DeskI18n.txh('保存连接设置') + '</button> '
    + '<button type="button" class="sm-link-btn sm-phone-ts-refresh">' + DeskI18n.txh('刷新状态') + '</button>'
    + '<p class="sm-prov-line sm-phone-ts-feedback" role="status" aria-live="polite"></p>';
  card.prepend(panel);
  const enabled = panel.querySelector('.sm-phone-ts-enabled');
  const port = panel.querySelector('.sm-phone-ts-port');
  const save = panel.querySelector('.sm-phone-ts-save');
  const feedback = panel.querySelector('.sm-phone-ts-feedback');
  const paint = () => {
    enabled.checked = config.enabled; port.value = config.port;
    enabled.disabled = port.disabled = !config.managed;
    save.disabled = !config.managed || Boolean(section._phoneSaveUnknown);
    feedback.textContent = !config.managed ? DeskI18n.tx('此入口由 CAROLINE_SERVE_PORT 管理；请先移除旧配置再使用此设置。')
      : config.restart_required ? DeskI18n.tx('设置已保存，重启 Caroline 后生效。') : '';
  };
  paint();
  panel.querySelector('.sm-phone-ts-refresh').onclick = () => renderPhoneConnectionSettings(section);
  save.onclick = async () => {
    if (section._phoneSaving) return;
    const nextPort = Number(port.value);
    if (!Number.isInteger(nextPort) || nextPort < 1024 || nextPort > 65535) {
      feedback.textContent = DeskI18n.tx('请输入 1024–65535 的整数端口。'); return;
    }
    section._phoneSaving = true; save.disabled = true;
    let confirmed = false;
    try {
      const response = await fetch('/workbench/tailscale', {method: 'PUT', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'}, signal: AbortSignal.timeout(10000),
        body: JSON.stringify({config: {enabled: enabled.checked, port: nextPort}, expected_revision: config.revision})});
      const result = await response.json();
      confirmed = result.state !== 'unknown' && response.status < 500;
      if (!response.ok) throw new Error(result.error || DeskI18n.tx('连接设置保存失败。'));
      config = result; paint();
      feedback.textContent = result.restart_required ? DeskI18n.tx('设置已保存，重启 Caroline 后生效。') : DeskI18n.tx('连接设置已保存。');
      if (!result.enabled) card.querySelector('[data-entry="tailscale"]')?.remove();
    } catch (error) {
      // A timeout is not permission to replay a write with an unknown outcome.
      if (!confirmed) section._phoneSaveUnknown = true;
      feedback.textContent = !confirmed
        ? DeskI18n.tx('保存结果未知，请刷新状态核对后再操作。') : error.message;
    } finally {
      section._phoneSaving = false;
      save.disabled = !config.managed || Boolean(section._phoneSaveUnknown);
      _phoneResumeRender(section);
    }
  };
}

function _phoneResumeRender(section) {
  if (!section._phoneRenderPending || section._phoneLoading || section._phoneSaving) return;
  section._phoneRenderPending = false;
  if (section.isConnected && !section.hidden && !document.getElementById('settings-modal')?.hidden) {
    void renderPhoneConnectionSettings(section);
  }
}

async function renderPhoneConnectionSettings(section) {
  if (section._phoneLoading || section._phoneSaving) {
    section._phoneRenderPending = true;
    return;
  }
  section._phoneLoading = true;
  const card = section.querySelector(".sm-phone-cards");
  card.innerHTML = '<div class="sm-card"><div class="sm-loading" role="status">' + DeskI18n.txh("检查连接状态…") + '</div></div>';
  const visible = () => section.isConnected && !section.hidden && !document.getElementById("settings-modal")?.hidden;
  try {
    const response = await fetch("/desk-lan-access/status", { cache: "no-store", credentials: "same-origin", signal: AbortSignal.timeout(20000) });
    if (!response.ok) throw new Error(DeskI18n.tx("连接状态读取失败（{status}）", { status: response.status }));
    const state = await response.json();
    if (!visible()) return;
    const ts = state.tailscale || null;
    section._phoneSaveUnknown = false;  // A fresh read resolves an uncertain save.
    section._phoneLanSaveUnknown = false;
    if (!state.local) {
      const via = location.protocol === "https:" && ts?.enabled ? DeskI18n.txh("已通过 Tailscale 连接。")
        : state.enabled ? DeskI18n.txh("已通过局域网连接。") : DeskI18n.txh("局域网入口未开放。");
      card.innerHTML = '<div class="sm-card"><div class="sm-prov-line" role="status">' + via
        + DeskI18n.txh("二维码和连接链接仅在电脑本机设置页显示。") + '</div></div>';
      return;
    }
    const entries = [];
    // A listener on an address this machine no longer owns yields a dead QR code.
    const lanStale = Boolean(state.lan_config?.active_missing);
    const lanFailed = Boolean(state.lan_config?.listen_failed);
    if (state.enabled && !lanStale) entries.push({ key: "lan", title: DeskI18n.txh("局域网连接"), address: state.address, url: state.url,
      note: DeskI18n.txh("当前使用 HTTP，仅适合可信局域网；更换网络后需重新配置。关闭入口需停用局域网监听并重启。") });
    if (ts?.url) entries.push({ key: "tailscale", title: DeskI18n.txh("Tailscale 连接（HTTPS）"), address: ts.address, url: ts.url,
      note: DeskI18n.txh("手机需安装 Tailscale 并登录同一账号。可在手机浏览器中添加到主屏幕。") });
    const tsHint = !ts ? "" : ts.url ? "" : ({
      missing: DeskI18n.tx("Tailscale 入口已开启，但本机未检测到 Tailscale。请安装并登录后，在终端执行："),
      offline: DeskI18n.tx("Tailscale 未登录或未运行。登录后在终端执行："),
      unconfigured: DeskI18n.tx("Tailscale Serve 尚未指向 Caroline。请在终端执行："),
      error: DeskI18n.tx("Tailscale 状态读取失败。请先在本机检查 CLI，再刷新状态。"),
      public: DeskI18n.tx("检测到 Tailscale Funnel 公网入口。请先关闭 Funnel；Caroline 不生成公网配对链接。"),
    }[ts.state] || DeskI18n.tx("Tailscale 入口状态未知。"));
    if (!entries.length && !tsHint) {
      card.innerHTML = '<div class="sm-card"><div class="sm-prov-line" role="status">' + (lanStale
        ? DeskI18n.txh("局域网入口监听的地址已不属于本机，二维码已停用。请按下方提示更新地址并重启 Caroline。")
        : lanFailed ? DeskI18n.txh("局域网入口未能开始监听，暂时无法生成二维码。请按下方提示处理。")
        : DeskI18n.txh("局域网入口未开放。请检查监听配置；配置变更后需要重启 Caroline。")) + '</div></div>';
      _phoneTailscaleControls(card, state.tailscale_config, section, state.tailscale_config_error);
      _phoneLanControls(card, state.lan_config, section, state.lan_config_error);
      return;
    }
    card.innerHTML = entries.map((entry) => '<div class="sm-card sm-phone-connection-card" data-entry="' + entry.key + '"><div class="sm-phone-pairing">'
      + '<div class="sm-phone-qr" role="img" aria-label="' + (entry.key === "lan" ? DeskI18n.txh("手机连接二维码") : DeskI18n.txh("Tailscale 连接二维码")) + '"></div>'
      + '<div class="sm-phone-copy"><b>' + entry.title + '</b><p class="sm-prov-line">' + DeskI18n.txh("用手机相机扫描二维码，在浏览器中打开。") + '</p>'
      + '<p class="sm-phone-address"></p><button type="button" class="sm-link-btn sm-phone-copy-link">' + DeskI18n.txh("复制连接链接") + '</button>'
      + '<p class="sm-prov-line sm-phone-feedback" role="status" aria-live="polite"></p>'
      + '<p class="sm-prov-line">' + entry.note + '</p></div></div>'
      + '<p class="sm-prov-line">' + DeskI18n.txh("二维码和链接包含访问凭据，请勿公开。") + '</p></div>').join("")
      + (tsHint ? '<div class="sm-card sm-phone-connection-card"><b>' + DeskI18n.txh("Tailscale 连接（HTTPS）") + '</b>'
        + '<p class="sm-prov-line sm-phone-ts-hint" role="status"></p><p class="sm-phone-address sm-phone-ts-command"></p></div>' : "");
    _phoneTailscaleControls(card, state.tailscale_config, section, state.tailscale_config_error);
    _phoneLanControls(card, state.lan_config, section, state.lan_config_error);
    if (tsHint) {
      card.querySelector(".sm-phone-ts-hint").textContent = tsHint;
      card.querySelector(".sm-phone-ts-command").textContent = ts.command || "";
    }
    if (!entries.length) return;
    // 链接与复制先独立可用；二维码组件加载不能阻塞这条连接路径。
    for (const entry of entries) {
      const block = card.querySelector('[data-entry="' + entry.key + '"]');
      block.querySelector(".sm-phone-qr").textContent = DeskI18n.tx("正在生成二维码…");
      block.querySelector(".sm-phone-address").textContent = entry.address;
      const feedback = block.querySelector(".sm-phone-feedback");
      block.querySelector(".sm-phone-copy-link").onclick = async () => {
        try {
          await navigator.clipboard.writeText(entry.url);
          feedback.textContent = DeskI18n.tx("连接链接已复制。");
        } catch (_) {
          feedback.textContent = DeskI18n.tx("无法自动复制，请手动复制下面的链接。");
          let input = block.querySelector(".sm-phone-link");
          if (!input) {
            input = document.createElement("input"); input.className = "sm-input sm-phone-link";
            input.readOnly = true; input.setAttribute("aria-label", DeskI18n.tx("手机连接链接"));
            block.querySelector(".sm-phone-copy").appendChild(input);
          }
          input.value = entry.url; input.focus(); input.select();
        }
      };
    }
    let makeQr = null, qrError = null;
    try { makeQr = await _phoneQrLibrary(); } catch (error) { qrError = error; }
    if (!visible()) return;
    for (const entry of entries) {
      const block = card.querySelector('[data-entry="' + entry.key + '"]');
      if (!block) continue;  // A save may have removed this entry while QR loading was pending.
      const feedback = block.querySelector(".sm-phone-feedback");
      try {
        if (qrError) throw qrError;
        const qr = makeQr(0, "M"); qr.addData(entry.url); qr.make();
        block.querySelector(".sm-phone-qr").innerHTML = qr.createSvgTag({ cellSize: 4, margin: 16, scalable: true });
      } catch (error) {
        block.querySelector(".sm-phone-qr").textContent = DeskI18n.tx("二维码不可用");
        feedback.textContent = DeskI18n.tx("{error}，可复制链接连接。", { error: error.message });
        console.error("phone QR", error.message);
      }
    }
  } catch (error) {
    if (visible()) {
      card.innerHTML = '<div class="sm-card"><div class="sm-prov-line" role="status"></div><button type="button" class="sm-link-btn">' + DeskI18n.txh("重试") + '</button></div>';
      card.querySelector(".sm-prov-line").textContent = error.message;
      card.querySelector("button").onclick = () => renderPhoneConnectionSettings(section);
    }
  } finally {
    section._phoneLoading = false;
    _phoneResumeRender(section);
  }
}

function _paintSystemArrangementsSettings(section, status, detailKind = "") {
  const card = section.querySelector(".sm-card") || section;
  if (!section.isConnected) return;
  const items = _arrSysCards(status || {}).filter((item) => item.kind === "memory");
  const active = items.find((item) => item.kind === detailKind);
  if (active) {
    section.classList.add("sm-system-arrangement-detail-open");
    card.innerHTML = '<div class="sm-system-arrangement-detail"></div>';
    const body = card.querySelector(".sm-system-arrangement-detail");
    const back = () => {
      _paintSystemArrangementsSettings(section, status, "");
      document.getElementById("sm-settings-scroll")?.scrollTo({ top: 0 });
      requestAnimationFrame(() => card.querySelector(`[data-kind="${active.kind}"] .arr-sys-head`)?.focus());
    };
    const repaint = (localOnly) => localOnly
      ? _paintSystemArrangementsSettings(section, status, active.kind)
      : renderSystemArrangementsSettings(section, active.kind);
    _arrSysRenderResource(body, active, back, repaint, {
      bodyClass: "sm-system-arrangement-detail arrangements-page arr-sys-resource-page", backLabel: DeskI18n.tx("系统安排"),
    });
    document.getElementById("sm-settings-scroll")?.scrollTo({ top: 0 });
    return;
  }
  section.classList.remove("sm-system-arrangement-detail-open");
  card.innerHTML = items.length ? `<div class="sm-system-arrangements">${items.map(_arrSysCard).join("")}</div>`
    : '<div class="sm-loading">' + DeskI18n.txh("暂无系统安排状态。") + '</div>';
  card.querySelectorAll(".arr-sys-agent").forEach((node) => {
    const item = items.find((candidate) => candidate.kind === node.dataset.kind);
    if (!item) return;
    node.querySelector(".arr-sys-head").onclick = () => _paintSystemArrangementsSettings(section, status, item.kind);
  });
  if (items.length) {
    const picker = document.createElement("div");
    picker.className = "sm-field sm-memory-engine";
    card.appendChild(picker);
    renderMemoryEnginePicker(picker, () => renderSystemArrangementsSettings(section));
  }
}

async function renderSystemArrangementsSettings(section, detailKind = "") {
  const card = section.querySelector(".sm-card") || section;
  card.innerHTML = '<div class="sm-loading">' + DeskI18n.txh("读取中…") + '</div>';
  let status = null;
  try { status = await api("/workbench/agents/status", { timeout: 20000 }); }
  catch (error) { card.innerHTML = `<div class="sm-loading">${DeskI18n.txh("读取失败：{error}", { error: error.message || error })}</div>`; return; }
  _paintSystemArrangementsSettings(section, status, detailKind);
}

// 设置页里那一节的正文。取数与 HTML 都复用任务页那套(tpTaskRows / tpStatsHtml),
// 不另写一份——两处显示的数一旦各算各的,对不上时没人说得清哪个对。
async function renderTaskStatsSection(box) {
  if (typeof tpTaskRows !== "function") { box.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("统计不可用。") + '</div>'; return; }
  let rows = [];
  try { rows = await tpTaskRows(); }
  catch (e) { box.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("读取失败：{error}", { error: e.message }) + "</div>"; return; }
  if (!box.isConnected) return;
  if (!rows.length) { box.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("还没有助理。") + '</div>'; return; }
  const byOpen = rows.slice().sort((a, b) => b.open.length - a.open.length);
  box.innerHTML = tpStatsHtml(byOpen, _tpAgg(rows));
  _tpWireTrend(box, byOpen);   // 柱状图的悬停提示:与任务页同一套接线
}
// 登录态呈现(B 方案):已登录=灰色细线对勾+次级文本,未登录=纯文本;颜色只留给异常。
const _PV_CHECK = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>';
function _pvState(on, text) {
  return `<span class="pv-state ${on ? "on" : "off"}">${on ? _PV_CHECK : ""}${DeskI18n.txh(text)}</span>`;
}
// 分组容器:纯排版用,不像 smSection 那样重载 appendChild——组里装的是整段 smSection
// 节点,不是零散的行,调用方直接 append 就够,不需要再找一层卡片。
function smGroup(title) {
  const g = document.createElement("div"); g.className = "sm-group";
  const h = document.createElement("div"); h.className = "sm-group-title"; h.textContent = DeskI18n.tx(title);
  g.appendChild(h);
  return g;
}
function smSection(title, hint, icon) {
  // 仿 codex:标题/说明在卡外,配置正文装进圆角卡片(.sm-card)。
  // 返回的节点重载 appendChild/append:调用方无感,内容自动落卡内。
  // icon 可选:各家引擎的品牌图标(取自 BRAND_ICONS,与引擎选择器同一份),挂在标题文字前——
  // 设置页要认出"这一节是哪家",原来全靠一行纯文字,而选引擎的地方到处都在用图标认牌子,
  // 这里补上同一份,不是重画一套(2026-08-24 用户实报)。没传就是原来的纯文字标题。
  const d = document.createElement("div"); d.className = "sm-section";
  d.innerHTML = `<div class="sm-title">${icon ? `<span class="sm-title-ic">${icon}</span>` : ""}${DeskI18n.txh(title)}</div>` + (hint ? `<div class="sm-hint">${DeskI18n.txh(hint)}</div>` : "");
  const card = document.createElement("div"); card.className = "sm-card";
  HTMLElement.prototype.appendChild.call(d, card);
  d.appendChild = (n) => card.appendChild(n);
  d.append = (...n) => card.append(...n);
  return d;
}
