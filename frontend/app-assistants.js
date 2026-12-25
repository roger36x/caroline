// 助理拥有独立工作目录，外部目录通过右键菜单关联。
// Prompt 落 .workbench/workspaces/<id>.role.md，由后端注入系统约定(grounding/builder.py)。
// 每个助理固定一段长期会话(条目的 session 字段):点侧栏里的助理就接着这段聊;
// 会话不在了(被删或首次打开)才新建,并写回 session。记忆按工作流隔离,助理之间不共享。

const ASSISTANT_ENGINE_LABELS = { claude: "Claude Code", codex: "Codex", pi: "Pi", antigravity: "Antigravity", freehand: "Freehand" };
let _asstActive = "";
let _asstOpening = "";
const _asstChildFolded = new Set();
const _asstChildCreating = new Set();
const _asstChildClearing = new Set();

function assistantList() {
  const hidden = (typeof hiddenDomains !== "undefined" && hiddenDomains) || [];
  return (typeof domains !== "undefined" && domains || [])
    .filter((d) => d.kind === "assistant" && !hidden.includes(d.id));
}

// 助理的长期会话在页头显示助理名，而不是引擎按首句自动起的会话标题（如「Hi caroline」）。
function assistantNameForSession(sid) {
  if (!sid) return "";
  const a = assistantList().find((d) => d.session === sid);
  return a ? (a.name || a.id) : "";
}

function assistantTemporaryHeader(sid) {
  const row = typeof termById === "function" && termById(sid);
  if (!row?.assistant_parent) return "";
  const a = assistantList().find((d) => d.id === row.assistant_parent);
  const parentName = a ? (a.name || a.id) : "";
  return [parentName, row.assistant_child_name].filter(Boolean).join(" · ") || DeskI18n.t("assistant.childSession");
}

function refreshAssistantSessionTitle(sid) {
  if (!sid) return;
  if (typeof pActive !== "undefined" && pActive?.url === "chat:" + sid) setOverlayTitle(pActive);
  if (typeof _termHeadSid !== "undefined" && _termHeadSid === sid) {
    const s = termById(sid);
    if (s) setTermHead(s);
  }
}

function assistantAvatarHtml(a) {
  const text = String(a.avatar || (a.name || "?").trim().slice(0, 1) || "?");
  return `<span class="asst-av" aria-hidden="true">${escapeHtml(text)}</span>`;
}

function assistantChildOrderKey(parentId) {
  return "asst-children:" + parentId;
}

function orderAssistantChildren(parentId, rows) {
  const saved = (typeof wbState !== "undefined" && wbState?.sessionOrder?.[assistantChildOrderKey(parentId)]) || [];
  if (!saved.length) return rows;
  if (typeof applyOrder === "function") return applyOrder(rows, saved, (row) => row.id);
  const idx = new Map(saved.map((id, i) => [id, i]));
  return rows.map((row, i) => [row, i]).sort((a, b) => {
    const ia = idx.has(a[0].id) ? idx.get(a[0].id) : Infinity;
    const ib = idx.has(b[0].id) ? idx.get(b[0].id) : Infinity;
    return ia - ib || a[1] - b[1];
  }).map((pair) => pair[0]);
}

function bindAssistantChildReorder(host) {
  if (typeof makeReorderable !== "function") return;
  makeReorderable(host, ".asst-child-row", (el) => el.dataset.sid || "", (order, scope) => {
    const parentId = scope?.dataset?.parent || "";
    if (!parentId || !order.length) return;
    const key = assistantChildOrderKey(parentId);
    if (typeof wbState !== "undefined" && wbState) {
      wbState.sessionOrder = wbState.sessionOrder || {};
      const merged = typeof mergeOrderedSubset === "function"
        ? mergeOrderedSubset(wbState.sessionOrder[key], order) : order.slice();
      wbState.sessionOrder[key] = merged;
      if (typeof saveState === "function") saveState({ sessionOrder: { [key]: merged } });
    }
  }, { rowSel: ".asst-child-item", allowRowButton: true, dragThreshold: 6, sameParent: true });
}

function assistantChildRows(rows) {
  return (rows || []).filter((row) => row.assistant_parent)
    .sort((a, b) => (a.created || 0) - (b.created || 0) || a.id.localeCompare(b.id));
}

function assistantSessionWorking(sid) {
  if (!sid) return false;
  const row = typeof termById === "function" ? termById(sid) : null;
  if (typeof _hsViews !== "undefined") {
    const view = _hsViews.get(sid)
      || (row && (_hsViews.get(row.id) || (row.resume_id && _hsViews.get(row.resume_id))));
    // 只有可见且历史已载入的视图才比列表更新：它连着事件流，开始与结束都即时。
    // 隐藏视图在事件流断线重连后不补状态（见 hsRecoverLiveViews），冷恢复的标签页
    // 更是从未取过历史，busy 停在初值 false；这时仍以它为准，会把列表返回的
    // busy:true 盖掉。手机切后台、换网络时事件流常断，表现为手机上助理不闪。
    const live = view && view.historyReady && view.el
      && view.el.isConnected && view.el.offsetParent !== null;
    if (live) return !!view.busy || !!(row && row.agents);
  }
  if (!row) return false;
  const st = typeof termState === "function" ? termState(row) : (row.busy ? "working" : "");
  return st === "working" || st === "agents";
}

function paintAssistantActivity() {
  document.querySelectorAll?.("#asst-list .asst-item, #asst-list .asst-child-item").forEach((b) => {
    b.classList.toggle("is-working", assistantSessionWorking(b.dataset.sid || ""));
  });
}

function paintAssistantSelection(sid) {
  document.querySelectorAll?.("#asst-list .asst-item, #asst-list .asst-child-item").forEach((b) => {
    const active = sid ? b.dataset.sid === sid : b.classList.contains("asst-item") && b.dataset.id === _asstActive;
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "true");
    else b.removeAttribute("aria-current");
  });
}

function renderAssistants() {
  const host = document.getElementById("asst-list");
  if (!host) return;
  if (host.children?.length && document.body
      && (document.body.classList.contains("reorder-active") || document.body.classList.contains("reorder-pending"))) return;
  const children = assistantChildRows(typeof _termsList === "undefined" ? [] : _termsList);
  const registered = new Set((domains || []).filter((d) => d.kind === "assistant").map((d) => d.id));
  const label = (key) => escapeHtml(DeskI18n.t("assistant." + key));
  const childMarkup = (row, i) => {
    const name = escapeHtml(row.assistant_child_name || DeskI18n.t("assistant.childNumber", { n: i + 1 }));
    const sid = escapeHtml(row.id);
    return `<div class="asst-child-row" data-sid="${sid}">`
      + `<button class="side-fx asst-child-item" type="button" data-sid="${sid}">`
      + `<span class="asst-name">${name}</span></button></div>`;
  };
  host.innerHTML = assistantList().map((a) => {
    const id = escapeHtml(a.id), name = escapeHtml(a.name || a.id);
    const nested = orderAssistantChildren(a.id, children.filter((row) => row.assistant_parent === a.id));
    const expanded = !_asstChildFolded.has(a.id);
    return `<div class="asst-group"><div class="asst-row">`
      + `<button class="side-fx asst-item" type="button" data-id="${id}" data-sid="${escapeHtml(a.session || "")}">`
      + assistantAvatarHtml(a) + `<span class="asst-name">${name}</span></button>`
      + (nested.length ? `<button class="asst-child-fold asst-row-action" type="button" data-id="${id}" aria-label="${label("childList")} · ${name}" aria-controls="asst-children-${id}" aria-expanded="${expanded}"><svg viewBox="0 0 32 32" aria-hidden="true"><path d="m7 11 9 10 9-10"/></svg></button>` : "")
      + `</div>` + (nested.length ? `<div class="asst-children" id="asst-children-${id}" data-parent="${id}" ${expanded ? "" : "hidden"}>`
      + nested.map(childMarkup).join("") + `</div>` : "") + `</div>`;
  }).join("") + children.filter((row) => !registered.has(row.assistant_parent)).map(childMarkup).join("");
  // 名字被截断时才补全称；未截断时悬停不弹提示。宽度随侧栏变化，所以在悬停时判断。
  host.querySelectorAll(".asst-item, .asst-child-item").forEach((b) => {
    b.onmouseenter = () => {
      const n = b.querySelector(".asst-name");
      if (!n) return;
      if (n.scrollWidth > n.clientWidth + 1) b.title = n.textContent;
      else b.removeAttribute("title");
    };
  });
  host.querySelectorAll(".asst-item").forEach((b) => {
    b.onclick = () => openAssistantById(b.dataset.id);
    b.oncontextmenu = (e) => {
      e.preventDefault(); e.stopPropagation();
      return openAssistantMenu(b.dataset.id, e.clientX, e.clientY);
    };
  });
  host.querySelectorAll(".asst-child-fold").forEach((b) => {
    b.onclick = () => {
      const expanded = b.getAttribute("aria-expanded") === "true";
      if (expanded) _asstChildFolded.add(b.dataset.id);
      else _asstChildFolded.delete(b.dataset.id);
      b.setAttribute("aria-expanded", String(!expanded));
      document.getElementById(b.getAttribute("aria-controls")).hidden = expanded;
    };
  });
  host.querySelectorAll(".asst-child-item").forEach((b) => {
    b.onclick = () => openAssistantChild(termById(b.dataset.sid));
    b.oncontextmenu = (e) => {
      e.preventDefault(); e.stopPropagation();
      const row = termById(b.dataset.sid);
      const parent = row?.assistant_parent ? assistantList().find((d) => d.id === row.assistant_parent) : null;
      const menu = [];
      if (parent) {
        menu.push({
          ico: ICONS.plus,
          label: DeskI18n.t("assistant.newChild"),
          disabled: _asstChildCreating.has(row.id) || _asstChildClearing.has(row.id),
          fn: () => openAssistantChildDialog(parent, row),
        });
      }
      menu.push(
        { ico: WF_MENU_ICONS.rename, label: DeskI18n.t("menu.rename"), fn: () => renameAssistantChild(b.dataset.sid) },
        { ico: ICONS.clipboard, label: DeskI18n.t("assistant.copyRef"), fn: () => copyAssistantRef(b.dataset.sid) },
        { ico: ICONS.close, label: DeskI18n.t("assistant.clearChild"), danger: true, sep: true,
          fn: () => clearAssistantChild(b.dataset.sid) },
      );
      openCtxMenu(e.clientX, e.clientY, menu);
    };
  });
  bindAssistantChildReorder(host);
  paintAssistantSelection(typeof activeTermId === "undefined" ? "" : activeTermId);
  if (typeof paintAssistantActivity === "function") paintAssistantActivity();
}

function assistantChildrenPath(id) {
  return `/workbench/domains/${encodeURIComponent(id)}/assistant-children`;
}

function openAssistantChild(row) {
  if (!row?.assistant_parent || _asstChildClearing.has(row.id)) return;
  _asstActive = row.assistant_parent;
  const title = row.assistant_child_name || DeskI18n.t("assistant.childSession");
  attachTerminal(row.id, row.engine, { title, domain: row.domain });
  navPush({ kind: "sess", id: row.id, domain: row.domain });
}

function openAssistantChildDialog(a, sourceChild = null) {
  const createKey = sourceChild ? sourceChild.id : a.id;
  if (_asstChildCreating.has(createKey) || (sourceChild && _asstChildClearing.has(sourceChild.id))
      || document.querySelector(".asst-modal[open]")) return;
  const t = (key, params) => DeskI18n.t("assistant." + key, params);
  const html = (key, params) => escapeHtml(t(key, params));
  const sourceHint = sourceChild
    ? `<p class="asst-hint">${html("forkChildFrom", { name: sourceChild.assistant_child_name || t("childSession") })}</p>`
    : "";
  const dialog = document.createElement("dialog");
  dialog.className = "asst-modal asst-child-modal";
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-labelledby", "asst-child-dialog-title");
  dialog.innerHTML = `<form class="asst-form" autocomplete="off">
    <header class="asst-head"><h2 id="asst-child-dialog-title">${html("newChild")}</h2></header>
    <div class="asst-fields">
      <label class="arr-field asst-field"><span>${html("name")}</span>
        <input name="name" required maxlength="40" autofocus placeholder="${html("childNamePlaceholder")}"></label>
      ${sourceHint}
      <label class="arr-field asst-field asst-relink" hidden><span>${html("relinkSession")}</span>
        <select name="session"></select></label>
      <p class="asst-err" role="alert" hidden></p>
    </div>
    <footer class="asst-foot"><div class="asst-actions">
      <button type="button" class="asst-cancel">${html("cancel")}</button>
      <button type="submit" class="arr-primary">${html("createAction")}</button>
    </div></footer>
  </form>`;
  const form = dialog.querySelector("form");
  const input = form.elements.name, error = form.querySelector("[role=alert]");
  const cancel = form.querySelector(".asst-cancel"), submit = form.querySelector(".arr-primary");
  const showError = (message) => { error.textContent = message; error.hidden = !message; };
  const relink = form.querySelector(".asst-relink"), picked = form.elements.session;
  // 登记的对话找不到时才出现；不预选，由用户确认是哪一段。
  const showRelink = (rows) => {
    relink.hidden = !rows.length;
    picked.innerHTML = `<option value="">${html("relinkChoose")}</option>` + rows.map((r) =>
      `<option value="${escapeHtml(r.id)}">${escapeHtml(`${r.title || t("relinkUntitled")} · ${
        new Date(r.updated).toLocaleString(DeskI18n.locale, { dateStyle: "short", timeStyle: "short" })}`)}</option>`).join("");
    submit.textContent = t(rows.length ? "relinkAction" : "createAction");
  };
  cancel.onclick = () => dialog.close();
  dialog.addEventListener("cancel", (e) => { if (_asstChildCreating.has(createKey)) e.preventDefault(); });
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (_asstChildCreating.has(createKey)) return;
    const name = input.value.trim();
    if (!name) { showError(t("nameRequired")); input.focus(); return; }
    const session = relink.hidden ? "" : picked.value;
    if (!relink.hidden && !session) { showError(t("relinkRequired")); picked.focus(); return; }
    _asstChildCreating.add(createKey);
    input.readOnly = cancel.disabled = submit.disabled = picked.disabled = true;
    showError("");
    let child;
    const unlock = () => { input.readOnly = cancel.disabled = submit.disabled = picked.disabled = false; };
    if (session) {
      try {
        await assistantPatch(a.id, { session });
      } catch (error) {
        _asstChildCreating.delete(createKey);
        unlock();
        showError(t("relinkFailed") + (error.detail || error.message || error));
        return;
      }
      a.session = session;
      showRelink([]);
      renderAssistants();
      refreshAssistantSessionTitle(session);
    }
    try {
      const payload = sourceChild ? { name, source: sourceChild.id } : { name };
      child = await api(assistantChildrenPath(a.id), {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify(payload), timeout: 90000,
      });
      if (!child?.id || child.assistant_parent !== a.id || child.assistant_child_name !== name) throw new Error();
    } catch (error) {
      if ([400, 404, 409, 422].includes(error.status)) {
        const missing = error.code === "assistant_session_missing";
        const rows = (missing && error.data?.sessions) || [];
        showRelink(rows);
        showError(missing ? t(rows.length ? "sessionMissing" : "sessionNone") : error.detail || t("saveFailed"));
        unlock();
        (rows.length ? picked : input).focus();
      } else {
        dialog.close();
        _deskNotice(t("createChildFailed"));
        // Check the sidebar after a lost reply rather than retry the write automatically.
        refreshTerms({ maxAge: 0 });
      }
      return;
    } finally {
      _asstChildCreating.delete(createKey);
    }
    dialog.close();
    const row = { ...child, created: child.time?.created, time: child.time?.updated, session_id: child.id };
    _asstChildFolded.delete(a.id);
    _applyTermsList([row, ...(_termsList || []).filter((t) => t.id !== row.id)]);
    openAssistantChild(row);
  };
  document.body.append(dialog);
  dialog.showModal();
  input.focus();
}

async function renameAssistantChild(sid) {
  const row = termById(sid);
  if (!row?.assistant_parent || _asstChildClearing.has(sid)) return;
  const old = row.assistant_child_name || "";
  let name = "";
  try { name = (window.prompt(DeskI18n.t("assistant.renameChildPrompt", { name: old }), old) || "").trim(); } catch {}
  if (!name || name === old) return;
  try {
    const r = await api(`${assistantChildrenPath(row.assistant_parent)}/${encodeURIComponent(sid)}`, {
      method: "PUT", headers: { "content-type": "application/json" },
      body: JSON.stringify({ name }), timeout: 15000,
    });
    if (r?.assistant_child_name !== name) throw new Error();
  } catch (e) {
    _deskNotice(DeskI18n.t("assistant.renameChildFailed") + (e.detail ? "：" + e.detail : ""));
    refreshTerms({ maxAge: 0 });
    return;
  }
  const cur = termById(sid);
  if (cur) _applyTermsList((_termsList || []).map((t) => t.id === sid ? { ...t, assistant_child_name: name } : t));
  refreshAssistantSessionTitle(sid);
}

async function clearAssistantChild(sid) {
  const row = termById(sid);
  if (!row?.assistant_parent || _asstChildClearing.has(sid)
      || !window.confirm(DeskI18n.t("assistant.clearChildConfirm"))) return;
  _asstChildClearing.add(sid);
  const view = _hsViews.get(sid);
  if (view) { view.clearingTemporary = true; view.el.inert = true; }
  try {
    const r = await api(`${assistantChildrenPath(row.assistant_parent)}/${encodeURIComponent(sid)}?stop=1`,
      { method: "DELETE", timeout: 15000 });
    if (!r?.ok) throw new Error();
    const page = pages.find((p) => p.url === HS_PAGE(sid));
    const wasActive = overlayOpen && pActive === page;
    hsClearTemporaryView(sid);
    if (page) closePage(page, { remember: false });
    if (page && lastChatPage === page) lastChatPage = null;
    _applyTermsList((_termsList || []).filter((t) => t.id !== sid));
    const orderKey = assistantChildOrderKey(row.assistant_parent);
    if (typeof wbState !== "undefined" && wbState?.sessionOrder?.[orderKey]?.includes(sid)) {
      const pruned = wbState.sessionOrder[orderKey].filter((id) => id !== sid);
      wbState.sessionOrder[orderKey] = pruned;
      if (typeof saveState === "function") saveState({ sessionOrder: { [orderKey]: pruned } });
    }
    const parent = assistantList().find((a) => a.id === row.assistant_parent);
    if (wasActive && parent?.session && termById(parent.session)) openAssistantById(parent.id);
  } catch (e) {
    _deskNotice(DeskI18n.t("assistant.clearChildFailed") + (e.detail ? "：" + e.detail : ""));
    refreshTerms({ maxAge: 0 });
  } finally {
    if (view) { view.clearingTemporary = false; view.el.inert = false; }
    _asstChildClearing.delete(sid);
  }
}

// 复制“名称＋会话号”。会话号就是 caroline-msg 的收件地址，粘贴给别的助理即可联系它。
async function copyAssistantRef(sid) {
  const text = DeskI18n.t("assistant.refText",
    { name: assistantNameForSession(sid) || assistantTemporaryHeader(sid), sid });
  try {
    if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
    else hsCopy(text);
    _deskNotice(DeskI18n.t("assistant.refCopied"));
  } catch {
    _deskNotice(DeskI18n.t("assistant.refCopyFailed", { text }));
  }
}

async function openAssistantMenu(id, x, y) {
  const a = assistantList().find((d) => d.id === id);
  if (!a) return;
  const show = (folders, loading) => openCtxMenu(x, y, [
    { ico: ICONS.plus, label: DeskI18n.t("assistant.newChild"), disabled: _asstChildCreating.has(id), fn: () => openAssistantChildDialog(a) },
    { ico: ICONS.clipboard, label: DeskI18n.t("assistant.edit"), fn: () => openAssistantDialog(id) },
    { header: DeskI18n.t("assistant.folders"), sep: true, value: loading ? "…" : folders
      ? DeskI18n.t("wf.projectCount", { count: folders.length }) : DeskI18n.t("wf.readFailed") },
    ...(folders || []).map((folder) => ({ ico: WF_MENU_ICONS.project, label: assistantFolderName(folder),
      chev: true, fn: () => openAssistantFolderMenu(id, folder, x, y) })),
    { ico: WF_MENU_ICONS.addProject, label: DeskI18n.t("assistant.addFolder"), disabled: !folders, fn: async () => {
      const path = await pickFolder(DeskI18n.t("ide.folderPathPrompt"));
      if (path) await updateAssistantFolder(id, "add", path);
    } },
    { ico: WF_MENU_ICONS.memory, label: DeskI18n.t("wf.memory"), sep: true, fn: () => openWorkflowMemory(a) },
    { ico: WF_MENU_ICONS.rename, label: DeskI18n.t("assistant.rename"), fn: async () => {
      await renameDomain(a);
      refreshAssistantSessionTitle(a.session);
    } },
    { ico: ICONS.clipboard, label: DeskI18n.t("assistant.copyRef"), disabled: !a.session,
      fn: () => copyAssistantRef(a.session) },
    { ico: WF_MENU_ICONS.project, label: DeskI18n.t("assistant.openFiles"), fn: () => openFilesPage({ id, name: a.name }) },
    { ico: WF_MENU_ICONS.remove, label: DeskI18n.t("assistant.delete"), danger: true, sep: true,
      fn: () => deleteAssistant(a) },
  ]);
  const menu = show(null, true);
  let folders = null;
  try {
    const result = await api(assistantFoldersPath(id));
    if (Array.isArray(result?.repos)) folders = result.repos.filter((item) => typeof item?.path === "string" && item.path);
  } catch { /* 其余菜单操作不依赖目录接口。 */ }
  if (menu.isOpen()) show(folders, false);
}

function assistantFoldersPath(id) {
  return `/workbench/domains/${encodeURIComponent(id)}/repos`;
}

function assistantFolderName(folder) {
  return folder.path.split(/[\\/]/).filter(Boolean).pop() || folder.path;
}

function openAssistantFolderMenu(id, folder, x, y) {
  openCtxMenu(x, y, [
    { header: folder.path },
    { ico: WF_MENU_ICONS.project, label: DeskI18n.t("assistant.openFolder"),
      fn: () => openFilesPage({ id: "abs:" + folder.path, name: assistantFolderName(folder) }) },
    { ico: WF_MENU_ICONS.removeProject, label: DeskI18n.t("assistant.removeFolder"), danger: true, sep: true, fn: async () => {
      if (!window.confirm(DeskI18n.t("assistant.removeFolderConfirm", { path: folder.path }))) return;
      await updateAssistantFolder(id, "remove", folder.path);
    } },
  ]);
}

async function updateAssistantFolder(id, op, path) {
  try {
    const result = await api(assistantFoldersPath(id), {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ op, path }),
    });
    if (!result?.ok) throw new Error(result?.error || "");
    _deskNotice(DeskI18n.t(op === "add" ? "assistant.folderAdded" : "assistant.folderRemoved"));
  } catch (e) {
    _deskNotice(DeskI18n.t(op === "add" ? "assistant.addFolderFailed" : "assistant.removeFolderFailed")
      + (e?.message ? ": " + e.message : ""));
  }
}

async function deleteAssistant(a) {
  if (!window.confirm(DeskI18n.t("assistant.deleteConfirm", { name: a.name || a.id }))) return;
  try {
    const result = await api(`/workbench/domains/${encodeURIComponent(a.id)}`, { method: "DELETE" });
    if (!result?.ok) throw new Error(result?.error || "");
  } catch (e) {
    _deskNotice(DeskI18n.t("assistant.deleteFailed") + (e?.message ? ": " + e.message : ""));
    return;
  }
  // 仅注销助理，不关闭正在显示的会话，也不删除磁盘内容。
  if (_asstActive === a.id) _asstActive = "";
  await reloadDomains();
  refreshAssistantSessionTitle(a.session);
}

async function assistantPatch(id, patch) {
  const r = await api(`/workbench/domains/${encodeURIComponent(id)}/assistant`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(patch) });
  if (!(r && r.ok)) throw new Error((r && r.error) || "保存失败");
}

// 助理只有一段长期对话，默认引擎改了就要让这段对话一起换，否则改动永远用不上。
// 后端只保存选择，正在进行的回合不受影响，下一轮发送时才换；已打开的会话页随广播更新。
async function assistantSwitchSessionEngine(sid, engine) {
  try {
    await api(`/session/${encodeURIComponent(sid)}/engine`, {
      method: "PUT", headers: { "content-type": "application/json" },
      body: JSON.stringify({ engine }), timeout: 30000 });
  } catch (e) {
    const reason = String((e && e.message) || e).replace(/^HTTP \d+:?\s*/, "");
    _deskNotice(`${DeskI18n.t("assistant.engineSwitchFailed")}${reason}`);
  }
}

async function openAssistantById(id) {
  const a = assistantList().find((d) => d.id === id);
  if (!a) return;
  _asstActive = id;
  renderAssistants();
  if (typeof _termsList !== "undefined" && _termsList === null && typeof refreshTerms === "function") {
    try { await refreshTerms(); } catch {}
  }
  const s = a.session ? termById(a.session) : null;
  if (s) {
    attachTerminal(s.id, s.engine, { domain: id, cwd: s.cwd || "" });
    setTermHead(s);
    navPush({ kind: "sess", id: s.id, domain: id });
    return;
  }
  if (_asstOpening === id) return;   // 连点不重复建会话
  _asstOpening = id;
  try {
    const engine = a.engine || "";
    const made = await newHtmlSession(engine ? { domain: id, engine } : { domain: id });
    const sid = made && (made.id || made.sessionID);
    if (!sid) return;
    if (a.model) {
      const eng = (made && made.engine) || engine
        || hsNewSessionEngine(typeof shepherdMode !== "undefined" && !!shepherdMode);
      try {
        await api(`/session/${encodeURIComponent(sid)}/settings`, {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ opts: { model: a.model }, engine: eng }) });
      } catch (e) {
        _deskNotice("助理的默认模型没有设置成功：" + ((e && e.message) || e));
      }
    }
    try {
      await assistantPatch(id, { session: sid });
      a.session = sid;
      renderAssistants();
      refreshAssistantSessionTitle(sid);
    } catch (e) {
      _deskNotice("助理会话没有记录成功，下次打开会另建一段：" + ((e && e.message) || e));
    }
  } finally {
    _asstOpening = "";
  }
}

function assistantEngineOptions(selected) {
  const avail = (typeof engineInfo !== "undefined" && engineInfo && engineInfo.available) || null;
  return Object.keys(ASSISTANT_ENGINE_LABELS)
    .filter((id) => !avail || avail[id] || id === "claude" || id === selected)
    .map((id) => ({ id, label: ASSISTANT_ENGINE_LABELS[id] }));
}

async function openAssistantDialog(editId) {
  if (document.querySelector(".asst-modal[open]")) return;
  let cur = null;
  const t = (key) => DeskI18n.t(key);
  if (editId) {
    try { cur = await api(`/workbench/domains/${encodeURIComponent(editId)}/assistant`); }
    catch (e) { _deskNotice(`${t("assistant.loadFailed")}: ${e.message || e}`); return; }
  }
  if (document.querySelector(".asst-modal[open]")) return;
  const html = (key) => escapeHtml(t(key));
  const engines = assistantEngineOptions(cur?.engine);
  const m = document.createElement("dialog");
  m.className = "asst-modal";
  m.setAttribute("role", "dialog"); // 会话的全局 Escape 监听用它识别弹窗。
  m.setAttribute("aria-labelledby", "asst-dialog-title");
  m.innerHTML = `<form class="asst-form" autocomplete="off" novalidate>
    <header class="asst-head">
      <h2 id="asst-dialog-title">${html(editId ? "assistant.edit" : "assistant.create")}</h2>
      <button class="asst-close" type="button" aria-label="${html("common.close")}">${ICONS.close}</button>
    </header>
    <div class="asst-fields">
      <input class="asst-name-input" name="name" aria-label="${html("assistant.name")}" placeholder="${html("assistant.namePlaceholder")}" autofocus required>
      <div class="asst-role-block">
        <label class="asst-role-label" for="asst-role-input">${html("assistant.role")}</label>
        <div class="asst-role-editor">
          <textarea id="asst-role-input" name="role" rows="5" placeholder="${html("assistant.promptPlaceholder")}"></textarea>
        </div>
      </div>
      <p class="asst-err" role="alert" hidden></p>
    </div>
    <footer class="asst-foot">
      <label class="asst-engine">
        <span class="asst-engine-k">${html("assistant.engine")}</span>
        <span class="asst-engine-choice">
          <select name="engine"${cur?.session ? ' aria-describedby="asst-engine-hint"' : ""}>${
            engines.map((e) => `<option value="${escapeHtml(e.id)}">${escapeHtml(e.label)}</option>`).join("")}</select>
          <svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 4.5 3 3 3-3"/></svg>
        </span>
      </label>
      <div class="asst-actions">
        <button type="button" class="asst-cancel">${html("assistant.cancel")}</button>
        <button type="submit" class="arr-primary">${html(editId ? "assistant.save" : "assistant.createAction")}</button>
      </div>
      ${cur?.session ? `<p class="asst-hint" id="asst-engine-hint">${html("assistant.engineHint")}</p>` : ""}
    </footer>
  </form>`;
  const form = m.querySelector("form"), el = form.elements;
  el.name.value = cur?.name || "";
  el.role.value = cur?.role || "";
  el.engine.value = cur?.engine || engines[0]?.id || "claude";
  const initialEngine = el.engine.value;   // 老助理可能没存过引擎，要和界面初值比，不能和 cur.engine 比
  const err = form.querySelector(".asst-err");
  const showErr = (msg, invalidName = false) => {
    err.textContent = msg;
    err.hidden = !msg;
    if (msg && invalidName) el.name.setAttribute("aria-invalid", "true");
    else el.name.removeAttribute("aria-invalid");
  };
  const syncRoleHeight = () => {
    el.role.style.height = "auto";
    el.role.style.height = Math.min(Math.max(el.role.scrollHeight, 128), 240) + "px";
  };
  el.name.addEventListener("input", () => { if (el.name.value.trim()) showErr(""); });
  el.role.addEventListener("input", syncRoleHeight);
  let busy = false;
  const close = () => { if (!busy) m.close(); };
  form.querySelector(".asst-close").onclick = form.querySelector(".asst-cancel").onclick = close;
  form.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !e.isComposing && !busy) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
  m.addEventListener("cancel", (e) => { if (busy) e.preventDefault(); });
  m.addEventListener("close", () => m.remove(), { once: true });
  form.onsubmit = async (e) => {
    e.preventDefault();
    if (busy) return;
    const name = el.name.value.trim();
    if (!name) { showErr(t("assistant.nameRequired"), true); el.name.focus(); return; }
    const payload = { name, role: el.role.value.trim(), engine: el.engine.value };
    busy = true; showErr("");
    const btn = form.querySelector(".arr-primary"); btn.disabled = true;
    let id = editId;
    try {
      if (editId) {
        await assistantPatch(editId, payload);
      } else {
        id = "as-" + Date.now().toString(36);
        while ((domains || []).some((d) => d.id === id)) id += "-2";
        const r = await api("/workbench/domains", { method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ id, kind: "assistant", icon: "user", ...payload }) });
        if (!r?.ok) throw new Error(r?.error || t("assistant.saveFailed"));
      }
    } catch (ex) {
      showErr((ex.message || String(ex)).replace(/^HTTP \d+:?\s*/, ""));
      busy = false; btn.disabled = false;
      return;
    }
    m.close();
    if (editId && cur?.session && payload.engine !== initialEngine)
      await assistantSwitchSessionEngine(cur.session, payload.engine);
    await reloadDomains();
    if (!editId) await openAssistantById(id);
    else refreshAssistantSessionTitle(cur?.session);
  };
  document.body.appendChild(m);
  m.showModal();
  syncRoleHeight();
}
