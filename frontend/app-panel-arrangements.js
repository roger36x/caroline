// “安排”是 Caroline 定时调度的统一入口。它不聚合工作流 TASKS.md，也不镜像飞书消息触发：
// 到点把指令作为用户消息发给一个会话，执行过程和结果都留在会话里。系统任务展示记忆引擎的运行状态和详情。
const _ARR_ICONS = {
  down: "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\" width=\"12\" height=\"12\" class=\"desk-reviewed-icon\" data-desk-icon=\"_ARR_ICONS.down\" aria-hidden=\"true\"><g fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m6.8 11.8 8.3 8.8a1.25 1.25 0 0 0 1.8 0l8.3-8.8\" /></g></svg>",
  search: "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.1\" stroke-linecap=\"round\" stroke-linejoin=\"round\" class=\"desk-reviewed-icon\" data-desk-icon=\"_ARR_ICONS.search\" aria-hidden=\"true\"><g fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.1\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><circle cx=\"13.7\" cy=\"13.7\" r=\"8.7\" /><path d=\"m20.1 20.1 6.7 6.7\" /></g></svg>",
  calendar: "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.1\" stroke-linecap=\"round\" stroke-linejoin=\"round\" class=\"desk-reviewed-icon\" data-desk-icon=\"_ARR_ICONS.calendar\" aria-hidden=\"true\"><g fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.1\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><rect x=\"4.9\" y=\"6.8\" width=\"22.2\" height=\"20.2\" rx=\"4.3\" /><path d=\"M10.1 4.2v5.4M21.9 4.2v5.4M5.3 13.1h21.4M10.4 18.4h3.1M18.5 18.4h3.1M10.4 22.8h3.1\" /></g></svg>",
  chev: "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\" class=\"desk-reviewed-icon\" data-desk-icon=\"_ARR_ICONS.chev\" aria-hidden=\"true\"><g fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m11.8 6.8 8.8 8.3a1.25 1.25 0 0 1 0 1.8l-8.8 8.3\" /></g></svg>",
  close: "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\" class=\"desk-reviewed-icon\" data-desk-icon=\"_ARR_ICONS.close\" aria-hidden=\"true\"><g fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m7.2 7.2 17.6 17.6M24.8 7.2 7.2 24.8\" /></g></svg>",
  who: "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 32 32\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.1\" stroke-linecap=\"round\" stroke-linejoin=\"round\" class=\"desk-reviewed-icon\" data-desk-icon=\"_ARR_ICONS.who\" aria-hidden=\"true\"><g fill=\"none\" stroke=\"currentColor\" stroke-width=\"2.1\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><circle cx=\"16\" cy=\"10.1\" r=\"5.2\" /><path d=\"M5.7 27v-1.2a8 8 0 0 1 8-8h4.6a8 8 0 0 1 8 8V27\" /></g></svg>",
};
const _ARR_CREATE_PROMPT = "帮我创建一个安排。请使用 make-arrangement skill：先通过对话确认每次要做什么、何时执行；信息不足时继续问我。创建后由我在右侧信息栏的「安排」里确认才会生效。";
// 只有页面请求带此标记，后端据此区分用户本人与脚本、助理的调用。
const _ARR_HEADERS = { "content-type": "application/json", "X-Caroline-Settings": "1" };
let _arrCache = { items: [], peers: [], sessions: [], system: null, backend: "desktop", error: "" };
let _arrFilter = "all", _arrQuery = "", _arrSeq = 0, _arrTimer = 0, _arrSystemKind = "";
const _arrOpen = new Set();
const _ARR_ENVIRONMENTS = {
  local: { label: "本地", backend: "desktop", description: "到点把你的指令发给指定会话，由它执行。", empty: "还没有本地安排" },
};
let _arrSection = "local";
const _arrSections = Object.fromEntries(["local", "system"].map((key) => [key, { query: "", filter: "all", top: 0 }]));
function _arrEnvironmentAvailable() {
  const env = _ARR_ENVIRONMENTS[_arrSection];
  return !!env && !_arrCache.error && (env.backend === _arrCache.backend
    || (_arrCache.peers || []).some((peer) => peer.name === env.backend && peer.ok));
}
function _arrSelectSection(section) {
  if (!_arrSections[section] || (section === _arrSection && !_arrSystemKind)) return;
  const scroll = _resourceScroll("arrangements");
  _arrSections[_arrSection] = { query: _arrQuery, filter: _arrFilter, top: scroll.scrollTop };
  _arrSection = section; _arrQuery = _arrSections[section].query; _arrFilter = _arrSections[section].filter; _arrSystemKind = "";
  _arrPaint(); scroll.scrollTop = _arrSections[section].top;
  _resourcePaintNav();
}

function _arrAt(backend) {
  return backend ? `?backend=${encodeURIComponent(backend)}` : "";
}
function _arrAgo(ts) {
  if (!ts) return "还没有运行";
  const d = Math.max(0, Date.now() / 1000 - Number(ts));
  if (d < 90) return "刚刚";
  if (d < 3600) return `${Math.floor(d / 60)} 分钟前`;
  if (d < 86400) return `${Math.floor(d / 3600)} 小时前`;
  if (d < 172800) return "昨天";
  return `${Math.floor(d / 86400)} 天前`;
}
function _arrNext(ts) {
  if (!ts) return DeskI18n.t("arr.manualOnly");
  const d = Number(ts) * 1000 - Date.now();
  if (d <= 60000) return DeskI18n.t("arr.soon");
  if (d < 3600000) return DeskI18n.t("arr.inMinutes", { n: Math.ceil(d / 60000) });
  if (d < 86400000) return DeskI18n.t("arr.inHours", { n: Math.ceil(d / 3600000) });
  const x = new Date(Number(ts) * 1000);
  const time = `${String(x.getHours()).padStart(2, "0")}:${String(x.getMinutes()).padStart(2, "0")}`;
  // zh-CN 的 short 月份即「10月15日」，与原先手写格式一致；其他语言按各自习惯。
  return x.toLocaleDateString(DeskI18n.tag, { month: "short", day: "numeric" }) + " " + time;
}
function _arrTrigger(t) {
  t = t || { kind: "manual" };
  if (t.kind === "custom") {
    const unit = {day: "天", week: "周", month: "个月"}[t.unit] || "天";
    const days = t.unit === "week" ? `的${(t.weekdays || []).map((d) => "周" + "一二三四五六日"[d]).join("、")}` : "";
    const monthly = t.unit === "month" ? `（${Number((t.start_date || "").slice(-2))} 日，无此日期则在月末）` : "";
    return `每 ${t.every} ${unit}${days}${monthly} ${t.time} · ${t.start_date} 起 · ${t.end_date ? "截至 " + t.end_date + "（含当天）" : "永不截止"}`;
  }
  if (t.kind === "once") return `${t.date} ${t.time} · 仅一次`;
  if (t.kind === "interval") return `每隔 ${t.minutes} 分钟`;
  if (t.kind === "daily") return `每天 ${t.time}`;
  if (t.kind === "weekdays") return `工作日 ${t.time}`;
  if (t.kind === "weekly") return `每周${"一二三四五六日"[Number(t.weekday) || 0]} ${t.time}`;
  return "仅手动";
}
function _arrSessionName(row) {
  if (!row) return "会话已删除";
  const home = domains.find((d) => d.id === row.domain);
  const owner = row.assistant_child_name || (home && home.name) || "";
  return [owner, row.title || "未命名会话"].filter(Boolean).join(" · ");
}
function _arrTarget(target) {
  if (target?.mode === "new") {
    const home = domains.find((d) => d.id === target.domain);
    return `${home ? home.name : "桌面"} · 每次新开会话`;
  }
  const row = _arrCache.sessions.find((x) => x.id === target?.session_id);
  return row || _arrCache.sessionsReady ? _arrSessionName(row) : "";
}
const _ARR_RUN_TEXT = { waiting: "等待会话空闲", running: "已发送，正在执行", succeeded: "上次完成", failed: "上次未完成", unknown: "结果待核对" };
function _arrAttention(x) { return !x.confirmed || ["failed", "unknown"].includes(x.last_run?.status); }
function _arrRows() {
  return (_arrCache.items || []).map((x) => ({ ...x, target_name: _arrTarget(x.target) }));
}
function _arrIconHtml() { return `<span class="arr-icon">${_ARR_ICONS.calendar}</span>`; }
function _arrRowHtml(x) {
  const key = `arr:${x.backend || "desktop"}:${x.id}`;
  const open = _arrOpen.has(key);
  const last = x.last_run || {};
  const paused = !x.enabled;
  const attention = _arrAttention(x);
  const lead = !x.confirmed ? "待你确认" : paused ? "已暂停" : (attention ? "需处理"
    : (["once", "custom"].includes(x.trigger?.kind) && !x.next_at ? "定时已结束" : _arrNext(x.next_at)));
  const sub = [x.target_name, _arrTrigger(x.trigger)].filter(Boolean).join(" · ");
  const ended = last.finished_at || last.started_at;
  const status = last.status ? `${_ARR_RUN_TEXT[last.status] || "上次未完成"}${ended && !["waiting", "running"].includes(last.status) ? ` · ${_arrAgo(ended)}` : ""}` : "等待首次发送";
  const search = `${x.name || x.id} ${sub}`.toLowerCase();
  const hidden = (_arrQuery && !search.includes(_arrQuery))
    || (_arrFilter === "attention" && !attention)
    || (_arrFilter === "paused" && !paused);
  const wait = x.expire_minutes ? `超过 ${x.expire_minutes} 分钟未送达就作废` : "一直等到会话空闲";
  const notes = [last.error, last.skipped ? `等待期间又到点 ${last.skipped} 次，未重复发送` : ""].filter(Boolean).join("；");
  const detail = `<div class="arr-detail-grid"><div><span>发送内容</span><b>${escapeHtml(x.instruction || "")}</b></div><div><span>发给</span><b>${escapeHtml(x.target_name)}</b></div><div><span>触发</span><b>${escapeHtml(_arrTrigger(x.trigger))}</b></div><div><span>会话忙时</span><b>${escapeHtml(wait)}</b></div></div>`
    + (x.confirmed ? "" : `<div class="arr-result"><span>待确认</span><b>这项安排由助理创建或修改。确认后，到点会以你的身份发送以上内容。</b></div>`)
    + (notes ? `<div class="arr-result"><span>最近一次</span><b>${escapeHtml(notes)}</b></div>` : "")
    + `<div class="arr-actions">${x.confirmed ? '<button data-act="run">立即发送</button>' : '<button class="arr-primary" data-act="confirm">确认并启用</button>'}<button data-act="toggle">${paused ? "恢复" : "暂停"}</button><button data-act="edit">配置</button>${last.session_id ? '<button data-act="result">打开会话</button>' : ""}<button class="danger" data-act="delete">删除</button></div>`;
  return `<article class="arr-row${open ? " open" : ""}${attention ? " attention" : ""}" data-key="${escapeHtml(key)}" data-id="${escapeHtml(x.id)}" data-backend="${escapeHtml(x.backend || "")}"${hidden ? " hidden" : ""}><div class="arr-main" role="button" tabindex="0" aria-expanded="${open}">${_arrIconHtml(x)}<span class="arr-copy"><b>${escapeHtml(x.name)}</b><span>${escapeHtml(sub)}</span></span><span class="arr-when"><b>${escapeHtml(lead)}</b><span>${escapeHtml(status)}</span></span><span class="arr-chev">${_ARR_ICONS.chev}</span></div><div class="arr-detail">${detail}</div></article>`;
}
function _arrPaint() {
  const body = _resourceBody("arrangements");
  if (!body || !body.classList.contains("arrangements-page")) return;
  body._resourceBack = null;
  const system = _arrSection === "system";
  const env = _ARR_ENVIRONMENTS[_arrSection];
  const allRows = _arrRows();
  const rows = env ? allRows.filter((x) => (x.backend || "desktop") === env.backend) : [];
  const available = _arrEnvironmentAvailable();
  const peer = env && (_arrCache.peers || []).find((p) => p.name === env.backend);
  const environmentError = env && !available ? (peer ? `${env.label}连接失败` : `尚未连接${env.label}`) : "";
  const systemCards = _arrSysCards(_arrCache.system || {}).filter((c) => c.kind === "memory");
  if (_arrSystemKind) {
    const card = systemCards.find((c) => c.kind === _arrSystemKind);
    if (card) {
      body._resourceBack = () => { _arrSystemKind = ""; _arrPaint(); };
      _arrSysRenderResource(body, card, body._resourceBack, _arrReloadSystem, {
        bodyClass: "md wf-page arrangements-page arr-sys-resource-page", backLabel: "系统安排",
      });
      _resourceSyncSearch();
      return;
    }
    _arrSystemKind = "";
  }
  body.className = "md wf-page arrangements-page";
  const visible = rows.filter((x) => {
    const attention = _arrAttention(x);
    const paused = !x.enabled;
    const search = `${x.name || x.id} ${x.target_name} ${_arrTrigger(x.trigger)}`.toLowerCase();
    return (!_arrQuery || search.includes(_arrQuery)) && (_arrFilter === "all" || (_arrFilter === "attention" && attention) || (_arrFilter === "paused" && paused));
  });
  const nexts = rows.filter((x) => x.enabled && x.confirmed && x.next_at).map((x) => x.next_at);
  const summary = _arrCache.error ? `读取失败：${_arrCache.error}`
    : environmentError ? environmentError
    : `${rows.length} 个安排${nexts.length ? ` · 下次发送 ${_arrNext(Math.min(...nexts))}` : ""}`;
  const running = systemCards.filter((c) => c.running).length;
  const matchingSystem = systemCards.filter((c) => (!_arrQuery || JSON.stringify(c).toLowerCase().includes(_arrQuery))
    && (_arrFilter === "all" || (_arrFilter === "attention" && c.stateClass === "warn") || (_arrFilter === "paused" && !c.running)));
  const systemHtml = systemCards.length ? matchingSystem.map(_arrSysCard).join("") || '<div class="wf-empty">没有匹配的系统安排</div>'
    : '<div class="wf-empty">状态接口不可用：重启 Caroline 后这里会显示记忆引擎</div>';
  const create = '<button class="arr-primary" data-new><span>新建安排</span>' + _ARR_ICONS.down + '</button>';
  const search = `<label class="arr-search">${_ARR_ICONS.search}<input placeholder="${system ? "搜索系统安排" : `搜索${env.label}安排`}" spellcheck="false" value="${escapeHtml(_arrQuery)}"></label>`;
  const filters = [["all", "全部"], ["attention", "需处理"], ["paused", system ? "已停止" : "已暂停"]];
  const toolbar = `<div class="arr-toolbar">${search}<div class="arr-filters">${filters.map(([key, label]) =>
    `<button type="button" data-filter="${key}" class="${_arrFilter === key ? "on" : ""}" aria-pressed="${_arrFilter === key}">${label}</button>`).join("")}</div></div>`;
  body.innerHTML = _resourceHeader(system ? "系统安排" : env.label,
    system ? "查看跟随 Caroline 运行的任务及其执行状态。" : env.description, available ? create : "")
    + toolbar
    + (system ? `<section class="arr-system-agents"><div class="arr-list-head"><b>随 Caroline 运行</b><span>${running} 运行 · ${systemCards.length - running} 停止</span></div><div id="arr-system-agents">${systemHtml}</div></section>`
      : `<div class="arr-list-head"><b>定时与手动安排</b><span>${escapeHtml(summary)}</span></div><div class="arr-list">${rows.length ? rows.map(_arrRowHtml).join("") : `<div class="arr-empty">${escapeHtml(environmentError || env.empty)}</div>`}</div>${rows.length && !visible.length ? '<div class="arr-no-match">没有匹配的安排。</div>' : ""}`);
  const newBtn = body.querySelector("[data-new]");
  if (newBtn) newBtn.onclick = () => openAddMenu(newBtn, [
    { label: "用 Caroline 创建", desc: "在聊天中说明需求，由 Caroline 帮你设置", fn: _arrCreateWithDesk },
    { label: "手动设置", desc: "直接填写发送内容、会话与时间", fn: () => _arrEditSheet() },
  ]);
  const inp = body.querySelector(".arr-search input");
  let composing = false;
  const commitQuery = () => { _arrQuery = inp.value.trim().toLowerCase(); _arrPaint(); const n = body.querySelector(".arr-search input"); if (n?.getClientRects().length) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); } };
  inp.oncompositionstart = () => { composing = true; };
  inp.oncompositionend = () => { composing = false; commitQuery(); };
  inp.oninput = (e) => { if (!composing && !e.isComposing) commitQuery(); };
  body.querySelectorAll("[data-filter]").forEach((b) => { b.onclick = () => { _arrFilter = b.dataset.filter; _arrPaint(); }; });
  body.querySelectorAll("#arr-system-agents .arr-sys-agent").forEach((el) => {
    el.querySelector(".arr-sys-head").onclick = () => { _arrSystemKind = el.dataset.kind; _arrPaint(); _resourceScroll("arrangements").scrollTop = 0; };
  });
  body.querySelectorAll(".arr-row").forEach((row) => {
    const main = row.querySelector(".arr-main");
    const toggle = () => { _arrOpen.has(row.dataset.key) ? _arrOpen.delete(row.dataset.key) : _arrOpen.add(row.dataset.key); _arrPaint(); };
    main.onclick = toggle;
    main.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } };
    row.querySelectorAll("[data-act]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); _arrAction(b.dataset.act, row); }; });
  });
  _resourceSyncSearch();
}
async function _arrReloadSystem() {
  try { _arrCache.system = await api("/workbench/agents/status", { timeout: 20000 }); } catch {}
  _arrPaint();
}
async function _arrLoad(seq) {
  const results = await Promise.allSettled([
    api("/workbench/arrangements", { timeout: 20000 }),
    api("/session", { timeout: 20000 }),
    api("/workbench/agents/status", { timeout: 20000 }),
  ]);
  if (seq !== _arrSeq) return;
  _arrCache.error = "";
  if (results[0].status === "fulfilled") {
    _arrCache.items = results[0].value.items || [];
    _arrCache.backend = results[0].value.backend || "desktop";
    _arrCache.peers = results[0].value.peers || [];
    // 在管理页确认、暂停或删除后，信息栏同步更新。
    hsSituationArrangementsPaint(hsSituationCurrentView(), _arrCache.items);
  }
  else _arrCache.error = results[0].reason.message || "取不到安排";
  if (results[1].status === "fulfilled") {
    _arrCache.sessions = (results[1].value || []).filter((x) => x.shepherd_mode && !x.shepherd_trial);
    _arrCache.sessionsReady = true;
  }
  if (results[2].status === "fulfilled") {
    _arrCache.system = results[2].value;
  }
  _arrPaint();
}
function openArrangementsPage(repaint) {
  if (repaint && !_resourceIsOpen("arrangements")) return;
  if (!repaint) {
    const { body } = openResourcePage("arrangements", "安排");
    body.className = "md wf-page arrangements-page";
  }
  _arrPaint();
  const seq = ++_arrSeq;
  _arrLoad(seq);
  clearTimeout(_arrTimer);
  _arrTimer = setTimeout(() => {
    if (_resourceIsOpen("arrangements")) openArrangementsPage(true);
  }, 10000);
}
async function _arrAction(act, row) {
  const item = (_arrCache.items || []).find((x) => x.id === row.dataset.id && (x.backend || "") === row.dataset.backend);
  if (!item) return;
  const at = _arrAt(item.backend);
  try {
    if (act === "edit") { _arrEditSheet(item); return; }
    if (act === "delete") {
      if (!confirm(`删除“${item.name}”？会话中的内容会保留。`)) return;
      await api(`/workbench/arrangements/${encodeURIComponent(item.id)}${at}`, { method: "DELETE" });
      _deskNotice("安排已删除");
    } else if (act === "toggle") {
      await api(`/workbench/arrangements/${encodeURIComponent(item.id)}/toggle${at}`, { method: "POST", headers: _ARR_HEADERS });
      _deskNotice(item.enabled ? "安排已暂停" : "安排已恢复");
    } else if (act === "run") {
      await api(`/workbench/arrangements/${encodeURIComponent(item.id)}/run${at}`, { method: "POST", headers: _ARR_HEADERS, timeout: 20000 });
      _deskNotice("已提交，会话空闲后发送");
    } else if (act === "confirm") {
      await api(`/workbench/arrangements/${encodeURIComponent(item.id)}/confirm${at}`, { method: "POST", headers: _ARR_HEADERS });
      _deskNotice("安排已确认");
    } else if (act === "result" && item.last_run?.session_id) {
      const sid = item.last_run.session_id;
      const session = _arrCache.sessions.find((x) => x.id === sid);
      await openHtmlSession(sid, session?.title || "对话", true, { domain: session?.domain || "" });
      return;
    }
    openArrangementsPage(true);
  } catch (e) { _deskNotice(e.message || "操作失败"); }
}
function _arrCloseSheet(sheet) {
  if (!sheet) return;
  document.removeEventListener("keydown", sheet._esc);
  sheet.remove();
}
function _arrSheet(title, sub) {
  document.querySelector(".arr-modal")?.remove();
  const m = document.createElement("div");
  m.className = "arr-modal";
  m.innerHTML = `<div class="arr-backdrop"></div><section class="arr-sheet" role="dialog" aria-modal="true"><div class="arr-sheet-head"><div><h2>${escapeHtml(title)}</h2>${sub ? `<p>${escapeHtml(sub)}</p>` : ""}</div><button class="arr-close" aria-label="关闭">${_ARR_ICONS.close}</button></div><div class="arr-sheet-body"></div></section>`;
  m._esc = (e) => { if (e.key === "Escape") _arrCloseSheet(m); };
  document.addEventListener("keydown", m._esc);
  m.querySelector(".arr-backdrop").onclick = () => _arrCloseSheet(m);
  m.querySelector(".arr-close").onclick = () => _arrCloseSheet(m);
  document.body.appendChild(m);
  return m;
}
async function _arrCreateWithDesk() {
  if (!_arrEnvironmentAvailable()) return;
  const env = _ARR_ENVIRONMENTS[_arrSection];
  try {
    const made = await newHtmlSessionWithPrompt({ domain: DESKTOP }, `${_ARR_CREATE_PROMPT}\n执行环境为${env.label}。`);
    if (!made) _deskNotice("没有创建会话");
  } catch (e) { _deskNotice(e.message || "创建会话失败"); }
}
function _arrTargetOptions(selected) {
  const option = (value, label) => `<option value="${escapeHtml(value)}"${value === selected ? " selected" : ""}>${escapeHtml(label)}</option>`;
  const sessions = [..._arrCache.sessions].sort((a, b) => (b.time?.updated || 0) - (a.time?.updated || 0));
  const homes = [{ id: "", name: "桌面" }, ...domains.filter((d) => d.id !== DESKTOP)];
  const known = !selected || sessions.some((x) => `session::${x.id}` === selected) || homes.some((d) => `new::${d.id}` === selected);
  return `<option value="" disabled${selected ? "" : " selected"}>选择会话</option>`
    + (known ? "" : `<option value="${escapeHtml(selected)}" selected disabled>原会话不可用</option>`)
    + `<optgroup label="发给现有会话">${sessions.map((x) => option(`session::${x.id}`, _arrSessionName(x))).join("")}</optgroup>`
    + `<optgroup label="每次新开会话">${homes.map((d) => option(`new::${d.id}`, d.name || d.id)).join("")}</optgroup>`;
}
function _arrFormTrigger(form) {
  const kind = form.elements.kind.value;
  const trigger = { kind };
  if (!["manual", "interval"].includes(kind)) trigger.time = form.elements.time.value;
  if (kind === "once") trigger.date = form.elements.date.value;
  if (kind === "interval") trigger.minutes = Number(form.elements.minutes.value);
  if (kind === "weekly") trigger.weekday = Number(form.elements.weekday.value);
  if (kind === "custom") {
    trigger.unit = form.elements.repeat_unit.value;
    trigger.every = Number(form.elements.repeat_every.value);
    trigger.start_date = form.elements.start_date.value;
    if (trigger.unit === "week") trigger.weekdays = [...form.querySelectorAll('[name="repeat_day"]:checked')].map((el) => Number(el.value)).sort((a, b) => a - b);
    if (form.elements.ending.value === "date") trigger.end_date = form.elements.end_date.value;
  }
  return trigger;
}

function _arrToday() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function _arrExpireOptions(current) {
  // 技能可以写入任意分钟数；非预设值单独列出，避免保存时被悄悄改掉。
  const values = [...new Set([0, 30, 60, 240, 1440, current])].sort((a, b) => a - b);
  return values.map((n) => `<option value="${n}"${n === current ? " selected" : ""}>${!n ? "一直等到空闲" : `最多等 ${n % 60 ? `${n} 分钟` : `${n / 60} 小时`}`}</option>`).join("");
}
function _arrEditSheet(item, options) {
  options = options || {};
  const editing = !!item;
  if (!editing && !_arrEnvironmentAvailable()) return;
  const target = item?.target || (options.sessionID ? { mode: "session", session_id: options.sessionID } : null);
  const selected = !target ? "" : target.mode === "new" ? `new::${target.domain || ""}` : `session::${target.session_id}`;
  const trig = (item && item.trigger) || { kind: "manual" };
  const m = _arrSheet(editing ? "配置安排" : "新建安排");
  const host = m.querySelector(".arr-sheet-body");
  host.innerHTML = `<form class="arr-form">`
    + `<div class="arr-field full"><label for="arr-instruction">要做什么</label>`
    + `<div class="arr-compose"><textarea id="arr-instruction" name="instruction" required placeholder="例如：汇总我的日程与未读消息，标出需要处理的。">${escapeHtml((item && item.instruction) || "")}</textarea>`
    + `<div class="arr-compose-foot"><label class="arr-chip">${_ARR_ICONS.who}<select name="target" required aria-label="发给谁">${_arrTargetOptions(selected)}</select></label></div></div></div>`
    + `<div class="arr-freq"><label for="arr-kind">频率</label><select id="arr-kind" name="kind"><option value="manual">仅手动</option><option value="once">指定日期，仅一次</option><option value="daily">每天</option><option value="weekdays">工作日</option><option value="weekly">每周</option><option value="interval">每隔一段时间</option><option value="custom">自定义重复</option></select></div>`
    + `<div class="arr-freq arr-timing"><span>执行时间</span>`
    + `<input name="date" type="date" aria-label="执行日期" value="${escapeHtml(trig.date || "")}">`
    + `<select name="weekday" aria-label="星期">${"一二三四五六日".split("").map((x, i) => `<option value="${i}"${Number(trig.weekday) === i ? " selected" : ""}>星期${x}</option>`).join("")}</select>`
    + `<input name="time" type="time" aria-label="执行时间" step="60" value="${escapeHtml(trig.time || "09:00")}">`
    + `<input name="minutes" type="number" aria-label="间隔分钟数" min="1" max="10080" step="1" value="${escapeHtml(String(trig.minutes || 60))}"><span class="arr-interval-unit">分钟</span></div>`
    + `<fieldset class="arr-repeat" hidden><legend>自定义重复</legend>`
    + `<div class="arr-freq"><label for="arr-repeat-every">重复频率</label><span class="arr-repeat-rate">每 <input id="arr-repeat-every" name="repeat_every" type="number" min="1" max="999" step="1" value="${escapeHtml(String(trig.every || 1))}"><select name="repeat_unit" aria-label="重复单位"><option value="day">天</option><option value="week">周</option><option value="month">月</option></select></span></div>`
    + `<div class="arr-repeat-days" role="group" aria-label="每周执行日期">${[6, 0, 1, 2, 3, 4, 5].map((d) => `<label><input type="checkbox" name="repeat_day" value="${d}"${(trig.weekdays || [new Date().getDay() === 0 ? 6 : new Date().getDay() - 1]).includes(d) ? " checked" : ""}><span>${"一二三四五六日"[d]}</span></label>`).join("")}</div>`
    + `<div class="arr-freq"><label for="arr-start-date">起始日期</label><input id="arr-start-date" name="start_date" type="date" value="${escapeHtml(trig.start_date || _arrToday())}"></div>`
    + `<div class="arr-freq arr-repeat-ending"><span>截止时间</span><label><input type="radio" name="ending" value="never"${trig.end_date ? "" : " checked"}>永不截止</label><label><input type="radio" name="ending" value="date"${trig.end_date ? " checked" : ""}>截止日期</label><input name="end_date" type="date" aria-label="截止日期（含当天）" value="${escapeHtml(trig.end_date || "")}"></div>`
    + `<p class="arr-repeat-summary" aria-live="polite"></p></fieldset>`
    + `<div class="arr-freq"><label for="arr-expire">会话忙时</label><select id="arr-expire" name="expire">${_arrExpireOptions(Number(item && item.expire_minutes) || 0)}</select></div>`
    + `<p class="arr-schedule-hint"></p>`
    + `<div class="arr-form-actions"><small>到点以你的身份发送，按会话当前的权限执行。</small><button type="button" data-cancel>取消</button><button class="arr-primary" type="submit">保存</button></div></form>`;
  const form = host.querySelector("form"), save = form.querySelector("[type=submit]");
  form.elements.kind.value = trig.kind || "manual";
  form.elements.repeat_unit.value = trig.unit || "week";
  const reveal = () => {
    const kind = form.elements.kind.value;
    const custom = kind === "custom";
    const weekly = form.elements.repeat_unit.value === "week";
    const repeat = form.querySelector(".arr-repeat");
    repeat.hidden = !custom; repeat.disabled = !custom;
    form.querySelector(".arr-repeat-days").hidden = !weekly;
    const days = [...form.querySelectorAll('[name="repeat_day"]')];
    days.forEach((el) => { el.disabled = !custom || !weekly; });
    days[0].setCustomValidity(custom && weekly && !days.some((el) => el.checked) ? "请至少选择一个星期" : "");
    for (const name of ["repeat_every", "start_date"]) form.elements[name].required = custom;
    const until = form.elements.end_date;
    until.hidden = form.elements.ending.value !== "date";
    until.disabled = !custom || until.hidden; until.required = !until.disabled;
    until.min = form.elements.start_date.value;
    form.querySelector(".arr-repeat-summary").textContent = custom ? _arrTrigger(_arrFormTrigger(form)) : "";
    const fields = { date: kind === "once", weekday: kind === "weekly",
      time: !["manual", "interval"].includes(kind), minutes: kind === "interval" };
    form.querySelector(".arr-timing").hidden = kind === "manual";
    for (const [name, visible] of Object.entries(fields)) {
      const field = form.elements[name];
      field.hidden = !visible; field.disabled = !visible; field.required = visible;
    }
    form.querySelector(".arr-interval-unit").hidden = kind !== "interval";
    form.querySelector(".arr-schedule-hint").textContent = kind === "manual" ? "保存后，点击「立即发送」时发送。"
      : kind === "interval" ? "从保存或恢复起计时；修改执行内容不会重置倒计时。"
      : `按本机时间发送${kind === "once" ? "，仅触发一次" : ""}。`;
  };
  const payload = () => {
    const [mode, id] = form.elements.target.value.split("::");
    return { instruction: form.elements.instruction.value.trim(),
      target: mode === "new" ? { mode, domain: id } : { mode, session_id: id },
      expire_minutes: Number(form.elements.expire.value),
      trigger: _arrFormTrigger(form), enabled: editing ? item.enabled : true };
  };
  form.oninput = reveal; form.onchange = reveal; reveal();
  if (!_arrCache.sessionsReady) api("/session", { timeout: 20000 }).then((rows) => {
    // 从会话右卡直接打开时，安排页尚未载入会话清单。
    _arrCache.sessions = (rows || []).filter((x) => x.shepherd_mode && !x.shepherd_trial); _arrCache.sessionsReady = true;
    if (form.isConnected) form.elements.target.innerHTML = _arrTargetOptions(form.elements.target.value || selected);
  }).catch(() => _deskNotice("取不到会话清单，请稍后重试"));
  form.querySelector("[data-cancel]").onclick = () => _arrCloseSheet(m);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const p = payload();
    if (!p.instruction) { form.elements.instruction.focus(); _deskNotice("先写清楚每次要做什么"); return; }
    if (!form.elements.target.value || form.elements.target.selectedOptions[0]?.disabled) { _deskNotice("请选择接收指令的会话"); return; }
    if (!form.reportValidity()) return;
    const at = _arrAt(item?.backend);
    const path = editing ? `/workbench/arrangements/${encodeURIComponent(item.id)}${at}` : `/workbench/arrangements${at}`;
    save.disabled = true;
    try {
      await api(path, { method: editing ? "PUT" : "POST", headers: _ARR_HEADERS, body: JSON.stringify(p), timeout: 20000 });
      _arrCloseSheet(m); _deskNotice(editing ? "安排已更新" : "安排已保存");
      if (typeof options.onSaved === "function") options.onSaved();
      else openArrangementsPage(true);
    } catch (err) { _deskNotice(err.message || "保存失败"); save.disabled = false; }
  };
  setTimeout(() => form.elements.instruction.focus(), 50);
}
