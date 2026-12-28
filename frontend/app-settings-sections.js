// 由 app-settings.js 分拆(2026-08-27,纯搬移;specs/2026-08-27-repo-partition-2.md),第 2/4 片
// 浏览器操控小节：Caroline 内置浏览器是常驻能力，不需要逐引擎开关；这里呈现真实通道、
// 三种授权路径和已有站点授权。外部 Chrome/Playwright 的旧接口仅保留兼容，不再占默认页。
async function renderBrowserSection(box) {
  const card = box.querySelector(".sm-card");
  if (card) card.replaceChildren();
  const loading = document.createElement("div"); loading.className = "sm-prov-line"; loading.textContent = DeskI18n.tx("读取中…");
  box.appendChild(loading);
  let probe, grantResult, grantsAvailable = true;
  try {
    probe = await api("/workbench/app-control/probe?app_id=browser", { timeout: 8000 });
    try { grantResult = await _apprNative("grantsList", { appId: "browser" }); }
    catch (_) { grantsAvailable = false; grantResult = { grants: [] }; }
  }
  catch (e) { loading.textContent = DeskI18n.tx("读取失败：{error}（后端路由需重启 Caroline 生效）", { error: e.message }); return; }
  loading.remove();
  const grants = Array.isArray(grantResult.grants) ? grantResult.grants : [];
  const ready = probe?.transport?.status === "ready" && probe?.app?.available === true;

  const status = document.createElement("div"); status.className = "brw-status-row";
  status.innerHTML = `<span class="pv-dot ${ready ? "on" : ""}"></span>
    <span class="it-name-cell"><span class="pv-name">${DeskI18n.txh("内置浏览器")}</span>
    <span class="pv-id-sub">Caroline App Control</span></span>
    ${_pvState(ready, ready ? "已就绪" : "不可用")}`;
  const test = document.createElement("button"); test.type = "button"; test.className = "sm-link-btn";
  test.textContent = DeskI18n.tx("测试连接");
  test.onclick = async () => {
    test.disabled = true; test.textContent = DeskI18n.tx("测试中…");
    try {
      const latest = await api("/workbench/app-control/probe?app_id=browser", { timeout: 8000 });
      test.textContent = latest?.transport?.status === "ready" && latest?.app?.available ? DeskI18n.tx("连接正常") : DeskI18n.tx("连接异常");
    } catch (e) { test.textContent = DeskI18n.tx("测试失败"); test.title = e.message; }
    finally { setTimeout(() => { if (test.isConnected) { test.disabled = false; test.textContent = DeskI18n.tx("测试连接"); } }, 1800); }
  };
  status.appendChild(test); box.appendChild(status);

  const paths = document.createElement("div"); paths.className = "brw-paths";
  const controlState = probe?.control?.status || "";
  const visibleState = ({ ready: "控制中", available_to_claim: "可以接管", busy: "使用中", paused: "已暂停" })[controlState]
    || "点击后可用";
  const rows = [
    ["隔离网页", "不使用你的 Cookie 与登录状态，Agent 可直接打开", DeskI18n.tx("直接可用")],
    ["登录态网页", "首次按站点确认，授权默认保留一天",
      grantsAvailable ? (grants.length ? DeskI18n.tx("已授权 {count} 个站点", { count: grants.length }) : DeskI18n.tx("使用时确认"))
        : DeskI18n.tx("桌面端管理")],
    ["当前标签页", "你点击“交给 Agent”后，Agent 才能接管", DeskI18n.tx(visibleState)],
  ];
  for (const [name, detail, state] of rows) {
    const row = document.createElement("div"); row.className = "brw-path-row";
    row.innerHTML = `<span class="it-name-cell"><span class="pv-name">${DeskI18n.txh(name)}</span>
      <span class="pv-id-sub">${DeskI18n.txh(detail)}</span></span><span class="pv-state">${escapeHtml(state)}</span>`;
    paths.appendChild(row);
  }
  box.appendChild(paths);

  const grantsBox = document.createElement("div"); grantsBox.className = "brw-grants";
  const grantsHead = document.createElement("div"); grantsHead.className = "brw-grants-head";
  grantsHead.innerHTML = '<span class="sm-sub">' + DeskI18n.txh("已授权站点") + '</span><span class="pv-id-sub">'
    + DeskI18n.txh("仅用于带登录态开页") + '</span>';
  grantsBox.appendChild(grantsHead);
  if (!grantsAvailable || !grants.length) {
    const empty = document.createElement("div"); empty.className = "sm-prov-line";
    empty.textContent = grantsAvailable ? DeskI18n.tx("暂无站点授权。") : DeskI18n.tx("授权记录仅可在 Caroline 桌面端查看和撤销。");
    grantsBox.appendChild(empty);
  } else {
    for (const grant of grants) {
      const row = document.createElement("div"); row.className = "brw-grant-row";
      const expiry = grant.expires_at ? new Date(grant.expires_at * 1000).toLocaleString(DeskI18n.tag, { hour12: false }) : "";
      row.innerHTML = `<span class="it-name-cell"><span class="pv-name">${escapeHtml(grant.origin || DeskI18n.tx("未知站点"))}</span>
        <span class="pv-id-sub">${expiry ? DeskI18n.txh("有效至 {time}", { time: expiry }) : DeskI18n.txh("授权有效")}</span></span>`;
      const revoke = document.createElement("button"); revoke.type = "button"; revoke.className = "sm-link-btn";
      revoke.textContent = DeskI18n.tx("撤销");
      revoke.onclick = async () => {
        revoke.disabled = true;
        try {
          await _apprNative("grantRevoke", { origin: grant.origin, scopeKey: grant.scope_key || "" });
          await renderBrowserSection(box);
        } catch (e) { revoke.disabled = false; alert(DeskI18n.tx("撤销失败：{error}", { error: e.message })); }
      };
      row.appendChild(revoke); grantsBox.appendChild(row);
    }
  }
  box.appendChild(grantsBox);
}
// 引擎凭证登录通用 TUI:app 内嵌 xterm 跑引擎原生 login(如 codex login)
// 登录终端弹窗：保留原有 shell、关闭与断线重连交互，只展示任务标题和终端。
async function _authTuiModal(termId, headTitle, engineTag, onClose) {
  const back = document.createElement("div"); back.className = "auth-tui-back";
  const panel = document.createElement("div"); panel.className = "auth-tui-panel auth-tui-terminal";
  const titleParts = String(headTitle || DeskI18n.tx("操作终端")).split(" · ");
  const titleText = (titleParts.shift() || DeskI18n.tx("操作终端"))
    .replace(/^claude\b/i, "Claude").replace(/^codex\b/i, "Codex").replace(/^pi\b/i, "Pi");
  const titleId = "auth-tui-title-" + String(termId).replace(/[^a-zA-Z0-9_-]/g, "");
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-modal", "true");
  panel.setAttribute("aria-labelledby", titleId);
  const head = document.createElement("div"); head.className = "auth-tui-head";
  const copy = document.createElement("div"); copy.className = "auth-tui-copy";
  const title = document.createElement("div"); title.className = "auth-tui-title";
  const strong = document.createElement("strong"); strong.id = titleId; strong.textContent = titleText;
  title.appendChild(strong);
  // 不展示命令副标题或运行时诊断。
  copy.append(title);
  const controls = document.createElement("div"); controls.className = "auth-tui-controls";
  const x = document.createElement("button"); x.className = "auth-tui-x"; x.type = "button";
  x.textContent = "×"; x.setAttribute("aria-label", DeskI18n.tx("关闭终端"));
  controls.append(x); head.append(copy, controls);
  const stage = document.createElement("div"); stage.className = "auth-tui-stage";
  const host = document.createElement("div"); host.className = "auth-tui-host";
  stage.appendChild(host);
  const foot = document.createElement("footer"); foot.className = "auth-tui-foot";
  const done = document.createElement("button"); done.type = "button"; done.className = "auth-tui-done";
  done.textContent = DeskI18n.tx("完成并返回");
  foot.append(done);
  panel.append(head, stage, foot); back.appendChild(panel); document.body.appendChild(back);
  let inst = null, closed = false, checking = false;
  const finish = () => {
    if (closed) return; closed = true;
    document.removeEventListener("visibilitychange", onVis);
    try { inst && inst.dispose(); } catch {}
    api(`/workbench/terminals/${encodeURIComponent(termId)}`, { method: "DELETE" }).catch(() => null);
    back.remove();
    // 登录发生在终端子进程里，Caroline 收不到 CLI 的完成事件。关闭终端就是用户明确返回
    // 设置页的时刻：先失效后端五分钟登录缓存，再重画；否则刚登录仍会沿用旧的“未登录”。
    _smCache = null;
    api("/workbench/setup", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh: true }) }).catch(() => null).finally(() => {
        if (typeof renderSettings === "function" && document.getElementById("sm-host")) renderSettings();
    });
    if (onClose) { try { onClose(); } catch {} }
  };
  x.onclick = finish; done.onclick = finish;
  back.addEventListener("mousedown", (e) => { if (e.target === back) finish(); });   // 点遮罩关闭

  // 断线 ≠ 进程退出。原来 ws 一 close 就 finish(收浮层 + 删终端):手机切去别的 app,
  // 浏览器把页面挂起、掐断 WebSocket,回来时跑了一半的向导连进程带浮层全没了;
  // PC 休眠、网络抖动同理(2026-08-26 用户实测)。所以 close 时先问后端终端还活着吗:
  // 活着就重连接回去，确认进程退出后按原有方式收起并复查。
  const stillAlive = async () => {
    try {
      const ls = await api("/workbench/terminals", { timeout: 8000 });
      const t = (Array.isArray(ls) ? ls : []).find((it) => it.id === termId);
      return !!(t && t.alive !== false);
    } catch {
      // 查不到状态(刚恢复网络还没通)按活着处理:误留一个浮层可以再点 ×,
      // 误删一个跑了一半的向导找不回来。
      return true;
    }
  };
  const onDrop = async () => {
    if (closed || checking) return;
    checking = true;
    const alive = await stillAlive();
    checking = false;
    if (closed) return;
    if (alive) attach();
    else finish();
  };
  const attach = async () => {
    const got = await embedTerminal(host, termId, engineTag);
    if (closed) { try { got && got.dispose(); } catch {} return; }
    if (!got) { alert(DeskI18n.tx("无法显示终端，请返回设置检查。")); finish(); return; }
    inst = got;
    const socket = inst.ws;
    socket.addEventListener("close", () => { if (!socket._intentional) onDrop(); });
  };
  // 切回页面时主动查一次:有的浏览器挂起期间不派 close,回来 socket 半死,
  // 界面看着还在、敲什么都没反应。
  const onVis = () => {
    if (document.visibilityState === "visible" && inst && inst.ws.readyState > 1) onDrop();
  };
  document.addEventListener("visibilitychange", onVis);
  await attach();
}

// 保留普通 shell 与预填命令的登录方式，由用户按原有方式执行和输入。

async function openLoginTUI(initCmd, headTitle, source) {
  let r;
  try {
    r = await api("/workbench/shell", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ init: initCmd + " " }) });   // 末尾空格保留命令与光标间距
  } catch (e) { alert(DeskI18n.tx("打开登录终端失败：{error}", { error: e.message })); return; }
  if (!r || !r.id) { alert(DeskI18n.tx("打开登录终端失败")); return; }
  const engine = source?.engine || ({ "claude auth login": "claude", "codex login": "codex",
    "pi": "pi", "freehand login": "freehand" })[initCmd.trim()];
  await _authTuiModal(r.id, headTitle, "shell", async () => {
    if (!engine) return;
    try {
      await api("/workbench/auth-refresh", { method: "POST",
        body: JSON.stringify({ engine, provider: source?.provider || engine }) });
      if (typeof _hsViews !== "undefined") {
        for (const v of _hsViews.values()) if (typeof hsEngineSync === "function") hsEngineSync(v);
      }
    } catch { /* A failed probe preserves the error; closing a terminal is not login success. */ }
  });
}

async function openAntigravityLogin() {
  try {
    const r = await api('/workbench/settings', { method: 'PUT', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ login: 'antigravity' }) });
    if (!r?.ok) throw new Error('Antigravity');
    if (typeof _smCache !== 'undefined') _smCache = null;
  } catch {
    alert(DeskI18n.t('antigravity.loginFailed', {}, '请在 Caroline 本机确认已安装官方 agy CLI，再打开 Google 登录。'));
  }
}

let _updateStatusTimer = 0;
let _updateActionBusy = false;
let _lastUpdateStatus = null;
let _updateCompletionTimer = 0;

function _notifyUpdateCompletion(st) {
  if (!st?.completion_id || !["succeeded", "failed"].includes(st.completion_outcome)) return;
  const kind = st.completion_outcome === "succeeded" ? "update_succeeded" : "update_failed";
  try { window.webkit.messageHandlers.desktopNotification.postMessage({
    eventId: `update:${st.completion_id}:${st.completion_outcome}`, kind,
  }); } catch {}
}

// 新版本由后台下载并校验好；侧栏底部给一个入口，装不装、何时重启仍由用户决定。
function _paintUpdateReady(st) {
  const old = document.getElementById("foot-update");
  if (st?.state !== "staged" || st.dev || st.acceptance_unknown) { old?.remove(); return; }
  if (old) return;
  const settings = document.getElementById("settings-btn");
  if (!settings?.parentNode) return;
  const button = document.createElement("button");
  button.id = "foot-update"; button.className = "foot-be"; button.type = "button";
  DeskI18n.bind(button, "update.ready");
  button.onclick = () => openUpdateTUI();
  settings.after(button);
}

async function watchUpdateCompletions() {
  clearTimeout(_updateCompletionTimer);
  if (typeof isLocalView === "function" && !isLocalView()) return;
  let busy = false;
  try {
    const st = await api("/workbench/update-check");
    _notifyUpdateCompletion(st);
    _paintUpdateReady(st);
    busy = _updateInProgress(st);
  } catch {}
  _updateCompletionTimer = setTimeout(watchUpdateCompletions, busy ? 2000 : 30000);
}

function _updateInProgress(st) {
  return !!(st && (st.checking || ["downloading", "applying", "switching", "verifying", "apply_unknown"].includes(st.state)));
}

function _pollUpdateStatus(st) {
  clearTimeout(_updateStatusTimer);
  _updateStatusTimer = 0;
  if (!_updateInProgress(st)) return;
  _updateStatusTimer = setTimeout(() => {
    if (document.getElementById("smp-update-status") || document.getElementById("sm-update-status"))
      refreshUpdateStatus();
  }, 1000);
}

// 后台通常已下载好；手动点击仍只执行当前阶段。下载绝不连带安装，安装需明确确认中断会话。
async function openUpdateTUI() {
  if (_updateActionBusy) return;
  _updateActionBusy = true;
  let action = "检查更新";
  _paintUpdateStatus(_lastUpdateStatus);
  try {
    const st = await api("/workbench/update-check");
    _paintUpdateStatus(st);
    if (_updateInProgress(st)) return;
    if (st && (st.dev || st.state === "dev")) {
      alert(DeskI18n.tx("当前为开发版，版本由源码同步管理；此入口不会下载或安装发行包。"));
      return;
    }
    if (st && st.state === "staged") {
      action = "启动更新";
      let busy = 0;
      try { busy = (await api("/workbench/terminals")).filter((x) => x.busy || x.agents).length; } catch {}
      const suffix = busy ? "\n\n" + DeskI18n.tx("当前检测到 {count} 个任务仍在运行。", { count: busy }) : "";
      if (!confirm(DeskI18n.tx("更新到 {version} 并重启 Caroline？重启会中断所有会话。",
        { version: st.latest || st.staged_rev || DeskI18n.tx("新版本") }) + suffix)) return;
      const r = await api("/workbench/update/apply", { method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ confirm: st.staged_rev }) });
      if (!r || !r.ok) throw new Error((r && r.error) || DeskI18n.tx("启动失败"));
      return;
    }
    const download = !!(st && st.hasUpdate);
    action = download ? "下载更新" : "检查更新";
    const r = await api(download ? "/workbench/update/download" : "/workbench/update/check", { method: "POST" });
    if (!r || r.ok === false) throw new Error((r && r.error) || DeskI18n.tx("请求失败"));
    _paintUpdateStatus(r);
  } catch (e) { alert(DeskI18n.tx("{action}失败：{error}", { action: DeskI18n.tx(action), error: e.message })); }
  finally {
    _updateActionBusy = false;
    await refreshUpdateStatus();
  }
}

// 查更新:对比本地与远端 dist 版本，更新设置目录底部的版本状态。返回检查结果。
async function refreshUpdateStatus() {
  let st = null;
  try { st = await api("/workbench/update-check"); }
  catch { st = { ...(_lastUpdateStatus || {}), statusUnavailable: true }; }
  _paintUpdateStatus(st);
  return st;
}

function _paintUpdateStatus(st) {
  _lastUpdateStatus = st;
  const el = document.getElementById("smp-update-status") || document.getElementById("sm-update-status");
  _pollUpdateStatus(st);
  if (!el) return;
  const button = document.getElementById("smp-update");
  if (button) button.disabled = _updateActionBusy || (!st?.statusUnavailable && _updateInProgress(st));
  el.classList.toggle("has-update", !!(st && st.hasUpdate));
  if (button) button.classList.toggle("has-update", !!(st && (st.hasUpdate || st.state === "staged")));
  let key = "settings.update", params = {};
  if (st?.statusUnavailable) key = "update.offline";
  else if (st?.acceptance_unknown) key = "update.unconfirmed";
  else if (st && st.state === "downloading") { key = "update.downloading"; params = {progress: st.progress || 0}; }
  else if (st && st.checking) key = "update.checking";
  else if (st && (st.dev || st.state === "dev")) key = "update.dev";
  else if (st?.host_outdated) key = "update.hostMismatch";
  else if (st && st.state === "staged") key = "update.install";
  else if (st && st.state === "apply_unknown") key = "update.unconfirmed";
  else if (!st) key = "settings.update";
  else if (["applying", "switching", "verifying"].includes(st.state)) key = "update.applying";
  else if (st.state === "rolled_back" || st.state === "error") key = st.hasUpdate ? "update.retryDownload" : "update.recheck";
  else if (st.hasUpdate) key = "update.download";
  else if (st.reachable && !st.unknown) key = "update.latest";
  DeskI18n.bind(el, key, params);
  if (button) {
    const action = el.textContent;
    button.setAttribute("aria-label", action);
    const versions = st?.host_identity_known
      ? DeskI18n.tx("载荷 {payload} · 宿主 {host}", { payload: st.current || DeskI18n.tx("未知"), host: st.host_current || DeskI18n.tx("未知") }) : "";
    const tip = [versions, st?.error, st?.fix].filter(Boolean).join(" · ");   // 按钮文字已写出动作
    button.title = tip;
  }
}

// 助理之间 1 小时内最多自动转手几次。由后端执行，对这台电脑上的所有助理生效，不是当前设备的偏好。
function renderHopLimitSettings(section, state) {
  const row = document.createElement("div"); row.className = "sm-collab-row";
  row.innerHTML = '<div class="sm-collab-copy"><label for="sm-hop-limit"></label><p id="sm-hop-hint"></p></div>'
    + '<select class="sm-select" id="sm-hop-limit" aria-describedby="sm-hop-hint"></select>'
    + '<div class="sm-prov-line" role="status" aria-live="polite" hidden></div>';
  const select = row.querySelector("select"), note = row.querySelector(".sm-prov-line");
  DeskI18n.bind(row.querySelector("label"), "collab.limit");
  for (const n of [10, 30, 100, 0]) {
    const option = document.createElement("option"); option.value = String(n);
    DeskI18n.bind(option, n === 30 ? "collab.default" : n ? "collab.hourly" : "collab.none", { n });
    select.appendChild(option);
  }
  let saved = Number(state?.hourly_hops ?? 30);
  const paint = () => {
    select.value = String(saved);
    DeskI18n.bind(row.querySelector("p"), saved ? "collab.hint" : "collab.hintNone");
  };
  select.onchange = async () => {
    const next = Number(select.value);
    select.disabled = true; note.hidden = true;
    try {
      const r = await api("/workbench/settings", { method: "PUT", headers: { "content-type": "application/json" },
        body: JSON.stringify({ collaboration: { hourly_hops: next } }), timeout: 15000 });
      if (!r?.ok) throw new Error(r?.error || "");
      saved = next;
      if (_smCache) _smCache.s.collaboration = { hourly_hops: next };
    } catch (e) {
      _smCache = null;   // 是否写入不确定时，下次打开重新读取
      note.hidden = false;
      note.textContent = DeskI18n.tx("保存失败：{error}", { error: e.detail || e.message || e });
    }
    select.disabled = false;
    paint();
  };
  paint();
  section.appendChild(row);
}

// 已删除助理：删除助理只把登记移入归档，会话、工作目录和记忆仍在磁盘；这里可以恢复，
// 或二次确认后彻底删除（后端 workflow/archive.py）。归档表出现前删除的助理没有名称，显示为“未命名助理”。
function _archivedSize(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + " MB";
  if (n >= 1024) return Math.round(n / 1024) + " KB";
  return n + " B";
}

function _archivedMeta(item) {
  const parts = [];
  if (item.deleted_at) {
    const d = new Date(item.deleted_at * 1000);
    const pad = (v) => String(v).padStart(2, "0");
    parts.push(DeskI18n.tx("删除于 {date}", { date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` }));
  } else {
    parts.push(DeskI18n.tx("删除时间未记录"));
  }
  parts.push(DeskI18n.tx("{count} 个会话", { count: item.sessions || 0 }));
  parts.push(DeskI18n.tx("占用 {size}", { size: _archivedSize(item.bytes) }));
  return parts.join(" · ");
}

async function renderArchivedAssistantsSection(section) {
  const card = section.querySelector(".sm-card") || section;
  card.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("读取中…") + "</div>";
  let items;
  try { items = (await api("/workbench/archived-domains", { timeout: 20000 })).items || []; }
  catch (e) {
    card.innerHTML = '<div class="sm-prov-line" role="status"></div>';
    card.firstChild.textContent = DeskI18n.tx("读取失败：{error}", { error: e.message || e });
    return;
  }
  if (!section.isConnected) return;
  if (!items.length) {
    card.innerHTML = '<div class="sm-prov-line">' + DeskI18n.txh("没有已删除的助理。") + "</div>";
    return;
  }
  card.replaceChildren();
  for (const item of items) {
    const name = item.name || DeskI18n.tx("未命名助理");
    const row = document.createElement("div"); row.className = "sm-prov-head sm-archived-row";
    row.dataset.archivedId = item.id;
    row.innerHTML = '<span class="sm-archived-copy"><span class="pv-name"></span><span class="pv-id-sub"></span></span>';
    row.querySelector(".pv-name").textContent = (item.avatar ? item.avatar + " " : "") + name;
    row.querySelector(".pv-id-sub").textContent = item.id + " · " + _archivedMeta(item);
    const restore = document.createElement("button"); restore.type = "button";
    restore.className = "sm-link-btn"; restore.textContent = DeskI18n.tx("恢复");
    const purge = document.createElement("button"); purge.type = "button";
    purge.className = "sm-del"; purge.textContent = DeskI18n.tx("彻底删除");
    const busy = (on) => { restore.disabled = on; purge.disabled = on; };
    restore.onclick = async () => {
      busy(true);
      try {
        const r = await api(`/workbench/archived-domains/${encodeURIComponent(item.id)}/restore`, { method: "POST" });
        if (!r?.ok) throw new Error(r?.error || "");
        if (typeof reloadDomains === "function") await reloadDomains();
        renderArchivedAssistantsSection(section);
      } catch (e) {
        busy(false);
        alert(DeskI18n.tx("恢复失败：{error}", { error: e.detail || e.message || e }));
      }
    };
    purge.onclick = async () => {
      if (!confirm(DeskI18n.tx("彻底删除助理「{name}」？将永久删除它的 {count} 个会话、工作目录和项目记忆，无法恢复。关联的外部目录不受影响。", { name, count: item.sessions || 0 }))) return;
      busy(true);
      try {
        const r = await api(`/workbench/archived-domains/${encodeURIComponent(item.id)}`, { method: "DELETE", timeout: 60000 });
        if (!r?.ok) throw new Error(r?.error || "");
        renderArchivedAssistantsSection(section);
      } catch (e) {
        busy(false);
        alert(DeskI18n.tx("删除失败：{error}", { error: e.detail || e.message || e }));
        renderArchivedAssistantsSection(section);   // 部分会话可能已删除，按实际状态重读
      }
    };
    row.append(restore, purge);
    card.appendChild(row);
  }
}

// Only reveal the current unsaved input; saved secrets are never sent to the page.
const EYE_SVG = '<svg viewBox="0 0 32 32" width="15" height="15" data-desk-scattered="12" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M3.8 16Q8.4 8.6 16 8.6T28.2 16Q23.6 23.4 16 23.4T3.8 16Z"/><circle cx="16" cy="16" r="3.2"/></g></svg>';
function smSecretControl(input) {
  const wrap = document.createElement('div'); wrap.className = 'sm-key-wrap';
  input.classList.add('sm-input');
  const toggle = document.createElement('button');
  toggle.type = 'button'; toggle.className = 'sm-eye'; toggle.innerHTML = EYE_SVG;
  toggle.setAttribute('aria-label', DeskI18n.tx('显示 / 隐藏'));
  function reveal(visible) {
    input.type = visible ? 'text' : 'password';
    toggle.classList.toggle('on', visible);
    toggle.setAttribute('aria-pressed', String(visible));
  }
  reveal(false);
  toggle.onclick = () => reveal(input.type === 'password');
  wrap.addEventListener('focusout', e => { if (!wrap.contains(e.relatedTarget)) reveal(false); });
  wrap.append(input, toggle);
  return wrap;
}
