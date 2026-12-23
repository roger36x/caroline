// 助理记忆阅读页：右键「查看记忆」打开的只读项目模型，以及会话右卡复用的正文渲染。
// 旧的记忆卡片、Context 资料区和导入知识列表已无入口，2026-12-11 随设置页清理移除。
// frontmatter 由记忆引擎治理，阅读时只显示正文。
function _stripFm(t) { if (!t || !t.startsWith("---")) return t; const e = t.indexOf("\n---", 3); if (e < 0) return t; const nl = t.indexOf("\n", e + 4); return nl < 0 ? "" : t.slice(nl + 1); }
// 工作流右键「查看记忆」(2026-10-04)：只读展示记忆引擎为该工作流生成的项目模型。
// 完整项目正文直接进入会话上下文，界面展示同一正文，不再维护独立摘要。
// 不提供编辑：项目模型由记忆引擎定期整篇重写，界面上改了也会被覆盖；需要长期保留的约束走 pinned。
function projectMemoryBodyHtml(text, overviewOnly = false) {
  const holder = document.createElement("div");
  holder.innerHTML = md.render(_stripFm(String(text || "")));
  // 现行四节底图标题，以及旧六节、旧四节标题；文件中可能是中文或英文写法。
  const headings = new Map([["Project context", "项目概况"], ["Needs your input", "待你处理"],
    ["Progress and risks", "当前进展与风险"], ["Decisions and constraints", "已定方案与长期约束"],
    ["Awaiting your decision", "等你决定"], ["Awaiting your action", "等你操作"],
    ["Progress and next steps", "各事项的进展与下一步"], ["Risks and issues", "风险与问题"],
    ["Decisions & rejections", "已定方案"], ["Constraints & principles", "长期约束"],
    ["Open questions", "待确认问题"]]);
  const known = new Set(headings.values());
  holder.querySelectorAll("h2").forEach((node) => {
    const text = node.textContent.trim();
    const title = headings.get(text) || (known.has(text) ? text : "");
    if (title) node.textContent = DeskI18n.tx(title);
  });
  if (overviewOnly) {
    // 侧栏只取明确的项目概况章节；缺失时不拿全文或其他章节冒充概况。
    const titles = new Set(["Project context", "项目概况", DeskI18n.tx("项目概况")]);
    const heading = Array.from(holder.children).find(node => node.tagName === "H2"
      && titles.has(node.textContent.trim()));
    if (!heading) return "";
    const overview = document.createElement("div");
    let hasContent = false;
    for (let node = heading; node; node = node.nextElementSibling) {
      if (node !== heading && /^(H1|H2)$/.test(node.tagName)) break;
      overview.appendChild(node.cloneNode(true));
      if (node !== heading && node.textContent.trim()) hasContent = true;
    }
    return hasContent ? overview.innerHTML : "";
  }
  return holder.innerHTML;
}

// 页头的时效：何时生成，之后还有多少流水没整理进正文。数值由后端在读取时算出，不取文件里生成时写下的标记。
function projectMemoryMetaText(item, live) {
  const fresh = live && live.freshness;
  const time = fresh && fresh.generated ? fresh.generated.slice(5, 16).replace("T", " ") : (item && item.updated);
  const parts = [time ? DeskI18n.tx("更新于 {time}", { time }) : ""];
  if (fresh && fresh.covered_ts) {
    if (fresh.state === "pending") parts.push(DeskI18n.tx("新增 {count} 条待整理", { count: fresh.unread }));
    else if (fresh.state === "caught_up") parts.push(DeskI18n.tx("已追平"));
    else parts.push(DeskI18n.tx("无法核实是否有新记录"));
    if (fresh.processing === "running") parts.push(DeskI18n.tx("正在整理"));
    else if (fresh.processing === "failed") parts.push(DeskI18n.tx("上次整理失败"));
  }
  return parts.filter(Boolean).join(" · ");
}

// 正文之前的程序标注：哪些事项已有办结依据或存疑，哪些未结事项不在正文里。用户可在这里重开或确认办结。
function projectMemoryNotesHtml(live) {
  if (live && live.claims_state === "unknown") {
    return `<section class="wf-memory-notes"><p>${DeskI18n.txh("本次无法核实事项状态，正文未加标记。")}</p></section>`;
  }
  const data = live && live.claims;
  if (!data) return "";
  const words = { closed: "已办结", doubt: "存疑", open: "未结" };
  const row = (r, actions) => `<li><span class="wf-memory-state" data-state="${escapeHtml(r.state)}">` +
    `${DeskI18n.txh(words[r.state] || "未结")}</span><span class="wf-memory-item"><b>${escapeHtml(r.title)}</b>` +
    (r.basis ? `<span class="wf-memory-basis">${escapeHtml(r.basis)}</span>` : "") + `</span>` +
    actions.map(([action, label]) => `<button type="button" data-claim="${escapeHtml(r.id)}" ` +
      `data-action="${action}">${DeskI18n.txh(label)}</button>`).join("") + `</li>`;
  const act = (r) => r.state === "closed" ? [["reopen", "重开"]]
    : r.state === "doubt" ? [["close", "确认办结"], ["reopen", "仍未结"]] : [["close", "确认办结"]];
  const changed = new Set(data.changes.map((r) => r.id));
  const groups = [
    ["上版以来的变化", data.changes],
    ["不在正文中的未结事项", data.overflow.filter((r) => !changed.has(r.id))],
    ["最近办结", data.recent.filter((r) => !changed.has(r.id))],
  ].filter(([, rows]) => rows.length);
  if (!groups.length) return "";
  return `<section class="wf-memory-notes" aria-label="${DeskI18n.txh("事项状态")}">` + groups.map(([title, rows]) =>
    `<p class="wf-memory-notes-title">${DeskI18n.txh(title)}</p><ul>${rows.map((r) => row(r, act(r))).join("")}</ul>`
  ).join("") + `</section>`;
}

function projectMemoryReaderHtml(p, item, text) {
  return `<div class="hs-text md wf-memory-body" aria-label="${DeskI18n.txh("项目详情")}">${projectMemoryBodyHtml(text)}</div>` +
    `<p class="wf-memory-source">${DeskI18n.txh("检索编号")} <code>${escapeHtml(item.id || "")}</code></p>`;
}

// 目录只定位到正文标题，不分割或折叠项目模型。
function projectMemoryReaderNav(sheet, body) {
  const nav = document.createElement("nav");
  nav.className = "wf-memory-chapters";
  nav.setAttribute("aria-label", DeskI18n.tx("项目记忆"));
  const headings = Array.from(body.querySelectorAll(".wf-memory-body h2"));
  const labels = new Map([
    [DeskI18n.tx("项目概况"), DeskI18n.tx("概况")],
    [DeskI18n.tx("当前进展与风险"), DeskI18n.tx("进展与风险")],
    [DeskI18n.tx("已定方案与长期约束"), DeskI18n.tx("方案与约束")],
  ]);
  let requested = null;
  headings.forEach((heading, index) => {
    const button = document.createElement("button");
    button.type = "button";
    const fullLabel = heading.textContent.trim();
    button.textContent = labels.get(fullLabel) || fullLabel;
    button.setAttribute("aria-label", fullLabel);
    if (button.textContent !== fullLabel) button.title = fullLabel;   // 缩写时才补全称
    button.onclick = () => {
      body.scrollTop += heading.getBoundingClientRect().top - body.getBoundingClientRect().top - 24;
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
      // 末节较短或全文不足一屏时，标题可能无法贴顶，仍标记实际点击的章节。
      requested = { index, top: body.scrollTop };
      update();
    };
    button.dataset.chapter = String(index);
    nav.appendChild(button);
  });
  const update = () => {
    let current = 0;
    headings.forEach((heading, index) => {
      if (heading.getBoundingClientRect().top <= body.getBoundingClientRect().top + 48) current = index;
    });
    if (requested && Math.abs(requested.top - body.scrollTop) < 1) current = requested.index;
    else {
      requested = null;
      if (body.scrollTop > 0 && body.scrollTop + body.clientHeight >= body.scrollHeight - 2) current = headings.length - 1;
    }
    nav.querySelectorAll("button").forEach((button, index) => {
      if (index === current) button.setAttribute("aria-current", "location");
      else button.removeAttribute("aria-current");
    });
  };
  nav.hidden = !headings.length;
  sheet.insertBefore(nav, body);
  body.addEventListener("scroll", update, { passive: true });
  update();
}

async function openWorkflowMemory(p) {
  const previousFocus = document.activeElement;
  let observer;
  const projectName = p && (p.name || p.id) || "";
  const titleKey = /[A-Za-z0-9]$/.test(projectName) ? "{name} 的记忆" : "{name}的记忆";
  const title = projectName
    ? DeskI18n.tx(titleKey, { name: projectName })
    : DeskI18n.tx("项目记忆");
  const { back, sheet, body } = openFloatSheet({
    title,
    act: `<span class="wf-memory-meta" hidden></span>`,
    onClose: () => {
      if (observer) observer.disconnect();
      if (previousFocus && previousFocus.isConnected) previousFocus.focus({ preventScroll: true });
    },
  });
  sheet.classList.add("wf-memory-sheet");
  back.classList.add("wf-memory-back");
  // 覆盖左侧会话所在的面，而不是整个窗口；右侧应用和全局侧栏保持原状。
  const candidate = typeof pActive !== "undefined" && pActive && pActive.el;
  const rect = candidate && candidate.isConnected && candidate.getBoundingClientRect();
  const page = candidate && candidate.classList.contains("hs-page") && rect && rect.width && rect.height ? candidate : null;
  const host = page || document.getElementById("main-stage") || document.getElementById("main") || document.body;
  const fit = () => {
    const r = host.getBoundingClientRect();
    if (!host.isConnected || !r.width || !r.height) {
      if (_wfSheet === back) wfCloseTaskSheet();
      return;
    }
    back.style.left = r.left + "px";
    back.style.top = r.top + "px";
    back.style.width = r.width + "px";
    back.style.height = r.height + "px";
    back.style.setProperty("--wf-sheet-shift-x", "0px");
  };
  window.removeEventListener("resize", back._fit);
  back._fit = fit;
  window.addEventListener("resize", fit);
  observer = new ResizeObserver(fit);
  observer.observe(host);
  observer.observe(document.getElementById("main") || document.body);
  fit();
  sheet.querySelector(".wf-sheet-x").focus({ preventScroll: true });
  const view = document.createElement("article");
  view.className = "wf-memory-view";
  view.innerHTML = '<div class="pv-hint">' + DeskI18n.txh("正在读取…") + '</div>';
  body.appendChild(view);
  let item;
  try {
    item = ((await api(`/workbench/project-memory?domain=${encodeURIComponent(p.id)}`)).items || [])[0];
  } catch {
    view.innerHTML = '<div class="pv-hint">' + DeskI18n.txh("读取项目记忆失败。") + '</div>';
    return;
  }
  if (!back.isConnected) return;
  if (!item) {
    view.innerHTML = '<div class="pv-hint">' + (p.kind === "assistant"
      ? escapeHtml(DeskI18n.t("assistant.memoryEmpty"))
      : DeskI18n.txh("这个助理尚无项目记忆。会话记录保存后，由记忆引擎生成。")) + '</div>';
    return;
  }
  let txt = "";
  try { txt = await api(`/workbench/memory?name=${encodeURIComponent(item.path)}`); }
  catch { view.innerHTML = '<div class="pv-hint">' + DeskI18n.txh("读取项目模型正文失败。") + '</div>'; return; }
  if (!back.isConnected) return;
  const meta = sheet.querySelector(".wf-memory-meta");
  const paint = (live) => {
    if (meta) {
      meta.textContent = projectMemoryMetaText(item, live);
      meta.hidden = !meta.textContent;
    }
    // 带标记的正文由后端给出；没有时显示文件原文。
    const marked = live && live.claims && live.claims.body;
    view.innerHTML = projectMemoryNotesHtml(live) + projectMemoryReaderHtml(p, item, marked || txt);
    const old = sheet.querySelector(".wf-memory-chapters");
    if (old) old.remove();
    projectMemoryReaderNav(sheet, body);
  };
  paint(item.live || null);
  view.addEventListener("click", async (ev) => {
    const button = ev.target.closest("button[data-claim]");
    if (!button || button.disabled) return;
    button.disabled = true;
    try {
      const result = await api("/workbench/project-memory/claim", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ domain: p.id, id: button.dataset.claim, action: button.dataset.action }),
      });
      if (back.isConnected && result && result.live) paint(result.live);
      else button.disabled = false;
    } catch { button.disabled = false; }
  });
}

// 整理项目记忆用哪个引擎。默认跟随各助理当前的引擎；改选后所有助理统一用所选模型。
async function renderMemoryEnginePicker(box, onSaved) {
  box.innerHTML = '<label class="sm-flabel" for="sm-memory-engine">' + DeskI18n.txh("整理项目记忆使用的引擎") + '</label>'
    + '<select class="sm-select" id="sm-memory-engine" disabled><option>' + DeskI18n.txh("读取中…") + '</option></select>'
    + '<div class="sm-prov-line" role="status" aria-live="polite"></div>';
  const select = box.querySelector("select"), note = box.querySelector(".sm-prov-line");
  const paint = (state) => {
    select.replaceChildren();
    const add = (value, text, parent = select) => {
      const option = document.createElement("option");
      option.value = value; option.textContent = text;
      parent.appendChild(option);
    };
    add("follow", DeskI18n.tx("跟随助理当前引擎"));
    if (state.custom.length) add("custom", DeskI18n.tx("自定义 Pi 模型：{models}", { models: state.custom.join("、") }));
    const groups = new Map();
    state.choices.forEach((row) => {
      if (!groups.has(row.engine)) {
        const group = document.createElement("optgroup");
        group.label = row.engineLabel;
        select.appendChild(group);
        groups.set(row.engine, group);
      }
      add(row.id, row.id.endsWith(":default") ? DeskI18n.tx("默认模型") : row.label, groups.get(row.engine));
    });
    // 已选的模型可能暂时不可用；保留显示，不悄悄改成别的。
    if (![...select.options].some((option) => option.value === state.target)) {
      add(state.target, DeskI18n.tx("{target}（当前不可用）", { target: state.target }));
    }
    select.value = state.target;
    select.disabled = !!state.forced;
    note.textContent = state.forced ? DeskI18n.tx("已由环境变量指定，不能在这里修改。")
      : state.target === "follow" ? DeskI18n.tx("每个助理用自己当前的引擎和模型整理，会消耗该引擎的额度。")
        : DeskI18n.tx("所有助理的对话要点都会发给这个模型整理。");
  };
  let state;
  try { state = await api("/workbench/memory-engine", { timeout: 30000 }); }
  catch (error) { note.textContent = DeskI18n.tx("读取失败：{error}", { error: error.message }); return; }
  if (!box.isConnected) return;
  paint(state);
  select.onchange = async () => {
    const target = select.value;
    select.disabled = true;
    note.textContent = DeskI18n.tx("保存中…");
    try {
      state = await api("/workbench/memory-engine", { method: "POST",
        headers: { "content-type": "application/json" }, body: JSON.stringify({ target }), timeout: 30000 });
    } catch (error) {
      if (!box.isConnected) return;
      paint(state);
      note.textContent = DeskI18n.tx("保存失败：{error}", { error: error.message });
      return;
    }
    // 立即用新选择整理一轮，不必等下一次定时。
    try { await api("/workbench/agents/run-once", { method: "POST",
      headers: { "content-type": "application/json" }, body: JSON.stringify({ agent: "memory" }) }); } catch {}
    if (box.isConnected) onSaved ? onSaved() : paint(state);
  };
}
