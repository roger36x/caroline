// ---- @ 助理 -----------------------------------------------------------------
// 输入框里打 @ 选一个助理。界面显示高亮的「@名称」，正文里存的是带会话号的一段文字：
//   助理「名称」（会话号 adp_…）
// 草稿、排队、撤回、历史和后端都只认这段文字，输入框与气泡在显示时再还原成高亮，
// 所以任何一环都不必另存一份「谁是谁」的对照。正文不直接写 @名称：原生引擎会把 @词
// 当成引用文件，助理与目录同名时会把整个目录带进去。
const HS_REF_RE = /助理「([^「」\n]{1,80})」（会话号 ([A-Za-z0-9_-]{4,160})）|assistant “([^“”\n]{1,80})” \(session ([A-Za-z0-9_-]{4,160})\)/g;
const HS_REF_RECENT = "cd_at_recent";   // 仅当前设备：最近 @ 过的排在前面

function hsRefText(name, sid) {
  const n = String(name || "").replace(/[「」“”\s]+/g, " ").trim().slice(0, 80) || sid;
  return DeskI18n.locale === "en" ? `assistant “${n}” (session ${sid})` : `助理「${n}」（会话号 ${sid}）`;
}

// 把正文切成普通文字与引用两类片段。
function hsRefParts(text) {
  const out = [], s = String(text || "");
  let last = 0;
  for (const m of s.matchAll(HS_REF_RE)) {
    if (m.index > last) out.push(s.slice(last, m.index));
    out.push({ ref: m[0], name: m[1] || m[3], sid: m[2] || m[4] });
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}
// 只要一行文字的地方（待发清单、预览、会话名）用这个：不露出会话号。
function hsRefPlain(text) {
  return hsRefParts(text).map((p) => typeof p === "string" ? p : "@" + p.name).join("");
}

function hsRefNode(p) {
  const el = document.createElement("span");
  el.className = "hs-at";
  el.textContent = "@" + p.name;
  // 悬停给出完整归属，区分不同主助理名下的同名子助理。
  el.title = (typeof assistantNameForSession === "function"
    && (assistantNameForSession(p.sid) || assistantTemporaryHeader(p.sid))) || p.name;
  return el;
}
function hsRefAppend(el, text) {
  for (const p of hsRefParts(text)) {
    el.appendChild(typeof p === "string" ? document.createTextNode(p) : hsRefNode(p));
  }
}
function hsRefToken(p) {
  const el = hsRefNode(p);
  el.contentEditable = "false";
  el.dataset.ref = p.ref;   // hsInpText 读回的就是这段
  return el;
}

function hsRefCaret(node, at) {
  const sel = getSelection(), r = document.createRange();
  r.setStart(node, at); r.collapse(true);
  sel.removeAllRanges(); sel.addRange(r);
}

// 输入框里若有引用的原文（恢复草稿、翻历史、取回排队、粘贴），就地换成高亮。
// 由 hsCmdPaint 调用：内容变化的每条路都经过它。
function hsRefHydrate(v) {
  if (!v.inp.textContent.match(HS_REF_RE)) return;
  const nodes = [], walk = (n) => n.childNodes.forEach((c) => {
    if (c.nodeType === 3) nodes.push(c);
    else if (!c.dataset?.ref) walk(c);
  });
  walk(v.inp);
  for (const node of nodes) {
    const parts = hsRefParts(node.nodeValue);
    if (!parts.some((p) => typeof p !== "string")) continue;
    const sel = getSelection();
    let at = sel?.isCollapsed && sel.anchorNode === node ? sel.anchorOffset : -1, caret = null;
    // 不可编辑的节点后面没有文字时，光标没有落脚处。
    if (typeof parts.at(-1) !== "string" && node.nextSibling?.nodeType !== 3) parts.push(" ");
    const made = parts.map((p) => typeof p === "string" ? document.createTextNode(p) : hsRefToken(p));
    node.replaceWith(...made);
    parts.forEach((p, i) => {
      const len = (typeof p === "string" ? p : p.ref).length;
      if (at < 0 || caret) return;
      if (typeof p === "string" && at <= len) caret = [made[i], at];
      else if (at <= len) caret = made[i + 1] ? [made[i + 1], 0] : null;
      at -= len;
    });
    if (caret) hsRefCaret(...caret);
  }
}

// 光标前正在打的 @筛选词。@ 前面是英文或数字时不算，免得打邮箱时弹出名单。
function hsRefQuery(v) {
  const sel = getSelection(), node = sel?.anchorNode;
  if (!sel?.rangeCount || !sel.isCollapsed || node?.nodeType !== 3 || !v.inp.contains(node)) return null;
  const m = /(?:^|[^A-Za-z0-9._-])@([^@\n]{0,30})$/.exec(node.nodeValue.slice(0, sel.anchorOffset));
  return m && { node, from: sel.anchorOffset - m[1].length - 1, to: sel.anchorOffset, word: m[1].toLowerCase() };
}

function hsRefRecent() {
  try { const r = JSON.parse(localStorage.getItem(HS_REF_RECENT) || "[]"); return Array.isArray(r) ? r : []; }
  catch { return []; }
}

// 与侧栏同样的分组和顺序：主助理在前，子助理缩进列在它下面。当前会话自己、还没有会话的助理、
// 主助理已删除的子助理都不能选；主助理自己不能选但有子助理可选时，仍列出它的名字（top）表明归属。
function hsRefCandidates(v, word) {
  const terms = (typeof _termsList !== "undefined" && _termsList) || [];
  const can = (sid) => sid && sid !== v.sid;
  const match = (name) => name.toLowerCase().includes(word);
  const rows = [];
  for (const a of assistantList()) {
    const name = a.name || a.id, own = match(name);
    const kids = orderAssistantChildren(a.id, assistantChildRows(terms.filter((t) => t.assistant_parent === a.id)))
      .map((t) => ({ sid: t.id, name: t.assistant_child_name || t.title || t.id, child: true }))
      .filter((r) => can(r.sid) && (own || match(r.name)));
    if (own && can(a.session)) rows.push({ sid: a.session, name, avatar: a });
    else if (kids.length) kids[0].top = a;
    rows.push(...kids);
  }
  return rows;
}
// 顺序固定，便于按位置找；最近 @ 过的只用来决定默认选中哪一行，名称以筛选词开头的优先。
function hsRefBest(rows, word) {
  const recent = hsRefRecent();
  const score = (r) => {
    const i = recent.indexOf(r.sid);
    return (word && r.name.toLowerCase().startsWith(word) ? 0 : 100) + (i < 0 ? 50 : i);
  };
  return rows.reduce((best, r, i) => score(r) < score(rows[best]) ? i : best, 0);
}

// 与斜杠命令共用同一个弹窗和键盘操作，返回要列出的行；没有在打 @ 时返回 null。
function hsRefHits(v) {
  const q = hsRefQuery(v);
  if (!q) { v.refOff = v.refAt = -1; v.refWord = null; return null; }
  v.refAt = q.from;
  // Esc 只关掉当前这个 @ 的名单，同一行里再打一个仍会弹出。
  if (v.refOff === q.from || /^\s/.test(q.word)) return null;
  const rows = hsRefCandidates(v, q.word);
  if (v.refWord !== q.word) { v.refWord = q.word; v.slashIdx = hsRefBest(rows, q.word); }
  return rows.map((r) => ({ ref: r, n: r.name }));
}

// 名单里的一行。不可选的主助理也用它画，只是压暗。
function hsRefRow(r) {
  const row = document.createElement("div");
  row.className = "hs-sl" + (r.child ? " hs-sl-child" : "");
  row.innerHTML = (r.avatar ? assistantAvatarHtml(r.avatar) : "") + '<span class="hs-sl-n"></span>';
  row.querySelector(".hs-sl-n").textContent = r.name;
  return row;
}

function hsRefPick(v, r) {
  const q = hsRefQuery(v);
  if (!q) return;
  const range = document.createRange();
  range.setStart(q.node, q.from); range.setEnd(q.node, q.to); range.deleteContents();
  const token = hsRefToken({ ref: hsRefText(r.name, r.sid), name: r.name, sid: r.sid });
  const space = document.createTextNode(" ");
  range.insertNode(space); range.insertNode(token);
  v.inp.focus();
  hsRefCaret(space, 1);
  try {
    localStorage.setItem(HS_REF_RECENT,
      JSON.stringify([r.sid, ...hsRefRecent().filter((x) => x !== r.sid)].slice(0, 20)));
  } catch {}
  v.inp.dispatchEvent(new Event("input"));
}

// 一次退格删掉整个名字，连同选中时补的那个空格；不留半个名字。
function hsRefErase(v) {
  const sel = getSelection();
  if (!sel?.rangeCount || !sel.isCollapsed || !v.inp.contains(sel.anchorNode)) return false;
  const node = sel.anchorNode, at = sel.anchorOffset;
  let prev, pad = null;
  if (node.nodeType === 3) {
    const head = node.nodeValue.slice(0, at);
    if (head && !/^[ \u00a0]$/.test(head)) return false;
    prev = node.previousSibling;
    if (head) pad = node;
  } else prev = node.childNodes[at - 1];
  while (prev?.nodeType === 3 && !prev.nodeValue) prev = prev.previousSibling;
  if (!prev?.dataset?.ref) return false;
  if (pad) pad.deleteData(0, 1);
  const mark = document.createTextNode("");
  prev.replaceWith(mark);
  hsRefCaret(mark, 0);
  if (!v.inp.textContent) v.inp.replaceChildren();   // 占位文字只在完全为空时出现
  v.inp.dispatchEvent(new Event("input"));
  return true;
}

// 复制、剪切带上会话号；粘回输入框会重新变成高亮，粘到别处也能看出指的是谁。
function hsRefClip(v, ev) {
  const sel = getSelection();
  if (!sel?.rangeCount || sel.isCollapsed || !v.inp.contains(sel.anchorNode) || !v.inp.contains(sel.focusNode)) return;
  const box = document.createElement("div");
  box.appendChild(sel.getRangeAt(0).cloneContents());
  if (!box.querySelector("[data-ref]")) return;
  ev.preventDefault();
  ev.clipboardData.setData("text/plain", hsInpText(box));
  if (ev.type === "cut") document.execCommand("delete");
}
