// 助理完成、未完成或等人确认时，请原生壳弹系统通知。
// 页面只上报固定类型、会话号和名称（助理名，普通会话用会话名）；是否在前台、文案和点击动作由壳决定。
// 只有声明了支持的壳才启用：浏览器、手机、Windows 和旧版壳都不受影响。
(() => {
  const KEY = "cd_turn_notify";     // 仅当前设备，与外观偏好同一口径
  const SETTLE_MS = 1500;
  const supported = () => window.__carolineTurnNotify === 1
    && !!window.webkit?.messageHandlers?.desktopNotification;
  const enabled = () => {
    if (!supported()) return false;
    try { return localStorage.getItem(KEY) !== "0"; } catch { return true; }
  };
  const post = (kind, eventId, row) => {
    try {
      window.webkit.messageHandlers.desktopNotification.postMessage({
        kind, eventId, sessionId: String(row.session_id || row.id || ""),
        title: assistantNameForSession(row.id) || assistantTemporaryHeader(row.id)
          || stripTitleGlyph(row.title || ""), locale: DeskI18n.locale,
      });
    } catch {}
  };

  // 回合刚结束时，排队消息、定时留言或后台子代理可能马上接着跑；稍等再核对，只为真正停下的会话提醒。
  async function settled(p) {
    const sid = String(p.sessionID || ""), generation = Number(p.generation || 0);
    if (!sid || p.interrupted || _hsViews.get(sid)?.manualCompact) return;
    await new Promise((done) => setTimeout(done, SETTLE_MS));
    await refreshTerms({ maxAge: 0 });
    const row = termById(sid);          // 不在会话清单里的是内部会话
    if (!row || row.agents || Number(row.completion_generation || 0) > generation) return;
    if (enabled()) post(p.failed ? "turn_failed" : "turn_completed", `turn:${sid}:${generation}`, row);
  }

  window.turnNotifyEvent = (type, p) => {
    if (!enabled()) return;
    if (type === "session.idle") settled(p).catch(() => {});
    else if (type === "permission.asked") window.turnNotifyAsk(p.sessionID, p.id);
  };
  window.turnNotifyAsk = (sid, id) => {
    const row = enabled() && sid && id && termById(sid);
    if (row) post("needs_confirmation", `ask:${String(id).replace(/[^A-Za-z0-9:_-]/g, "_").slice(0, 160)}`, row);
  };
  // 浏览器操作和子代理的确认只能轮询得知；会弹通知的壳在后台也要继续问。
  window.turnNotifyEnabled = enabled;

  window.__openNotifiedSession = async (sid) => {
    if (typeof sid !== "string" || !sid) return;
    if (!termById(sid)) await refreshTerms({ maxAge: 0 });
    const row = termById(sid);
    if (!row) return;
    const item = [...document.querySelectorAll("#panel-list .term-item")].find((x) => termRowMatchesId(x, sid));
    if (item) { item.click(); return; }
    clearTermCompletion(row);
    attachTerminal(row.id, row.engine, { domain: row.domain || "", cwd: row.cwd || "" });
  };

  window.mountTurnNotifySettings = (host, route) => {
    if (!supported()) return;
    const section = smSection("系统通知", "Caroline 不在前台时，助理完成、未完成或需要你确认，会弹出系统通知。仅当前设备。", "");
    const title = section.querySelector(".sm-title");
    title.style.display = "flex"; title.style.alignItems = "center";
    const sw = document.createElement("button");
    sw.type = "button"; sw.style.marginLeft = "auto";
    sw.setAttribute("role", "switch");
    sw.setAttribute("aria-label", DeskI18n.tx("系统通知"));
    const paint = () => {
      sw.className = "sm-switch" + (enabled() ? " on" : "");
      sw.setAttribute("aria-checked", String(enabled()));
    };
    sw.onclick = () => { try { localStorage.setItem(KEY, enabled() ? "0" : "1"); } catch {} paint(); };
    paint();
    title.appendChild(sw);
    route(section);
    host.appendChild(section);
  };
})();
