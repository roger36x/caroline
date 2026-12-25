"""Caroline 侧栏只留「助理」与「应用」；助理可以有多个，每个是一条带个人设置的长期会话。"""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

FRONT = Path(__file__).resolve().parents[2] / "frontend"
HTML = (FRONT / "index.html").read_text(encoding="utf-8")
CSS = (FRONT / "style.css").read_text(encoding="utf-8")
NAV = (FRONT / "app-rail-nav.js").read_text(encoding="utf-8")
CHAT = (FRONT / "app-chat-page.js").read_text(encoding="utf-8")
ASST = (FRONT / "app-assistants.js").read_text(encoding="utf-8")


def test_sidebar_shows_only_assistant_and_apps():
    fixed = HTML[HTML.index('<div class="side-fixed">'):HTML.index('<div id="asst-list">')]
    assert re.findall(r'id="(fx-[a-z]+)"', fixed) == ["fx-tasks", "fx-new", "fx-assistant", "fx-apps"]
    assert 'data-desk-key="nav.assistant">助理<' in fixed
    assert 'id="asst-add"' not in HTML
    assert "#fx-tasks, #fx-new, #proj-head, #panel-list { display: none !important; }" in CSS


def test_footer_stays_at_the_bottom_when_the_session_tree_is_hidden():
    assert "#panel > .side-foot { margin-top: auto; }" in CSS


def test_assistant_entry_only_creates():
    assert '$("#fx-assistant").onclick = () => openAssistantDialog();' in NAV
    assert "openAssistantEntry" not in NAV and "openAssistantEntry" not in ASST


def test_assistants_listed_below_divider_in_middle_area():
    i_fixed_end = HTML.index('<div id="asst-list">')
    assert HTML.index('id="fx-apps"') < i_fixed_end < HTML.index('id="proj-head"')
    rule = CSS[CSS.index("#asst-list {"):]
    rule = rule[:rule.index("}")]
    assert "flex: 1 1 auto" in rule and "overflow-y: auto" in rule and "border-top" in rule
    assert "max-height" not in rule


@pytest.mark.skipif(not shutil.which("node"), reason="需要 Node 验证助理菜单交互")
def test_assistant_context_menu_routes_actions_and_guards_destructive_operations():
    script = r'''
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const a = { id: "as-one", kind: "assistant", name: "Caroline", session: "session-one" };
const b = { dataset: { id: a.id } };
const actions = [];
let menu, approved = false, deleteOk = true, picked = "", loadFolders;
const endpoint = "/workbench/domains/as-one/repos";
const folder = "/work/项目 1";
let repos = [{ path: folder }];
const sandbox = {
  domains: [a], hiddenDomains: [], DeskI18n: { t: key => key }, escapeHtml: String,
  // 只有一个主助理条目；子助理与折叠按钮的选择器不能也返回它，否则点击处理会被覆盖。
  document: { getElementById: () => ({ querySelectorAll: sel => sel.split(",").some(s => s.trim() === ".asst-item") ? [b] : [] }) },
  window: { confirm: () => approved }, ICONS: { clipboard: "clipboard" },
  WF_MENU_ICONS: { memory: "memory", rename: "rename", project: "project", remove: "remove",
    addProject: "plus", removeProject: "close" },
  openCtxMenu(x, y, items) {
    assert.equal(x, 12); assert.equal(y, 34); menu = items;
    return { isOpen: () => menu === items };
  },
  openWorkflowMemory: row => actions.push(["memory", row.id]),
  renameDomain: row => actions.push(["rename", row.id]),
  openFilesPage: row => actions.push(["files", row.id]),
  pickFolder: async () => picked,
  pActive: { url: "chat:session-one" }, setOverlayTitle: () => actions.push(["title"]),
  api: async (path, opts) => {
    if (!opts) { assert.equal(path, endpoint); return loadFolders ? loadFolders() : { repos }; }
    if (opts.method === "POST") {
      assert.equal(path, endpoint);
      const change = JSON.parse(opts.body);
      actions.push([change.op, change.path]);
      repos = change.op === "add" ? [...repos, { path: change.path }] : repos.filter(r => r.path !== change.path);
      return { ok: true };
    }
    actions.push([opts.method, path]);
    return { ok: deleteOk };
  },
  reloadDomains: async () => actions.push(["reload"]), _deskNotice: text => actions.push(["notice", text]),
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
vm.runInContext(`openAssistantDialog = id => edit(id); openAssistantById = id => chat(id);`,
  Object.assign(sandbox, { edit: id => actions.push(["edit", id]), chat: id => actions.push(["chat", id]) }));
(async () => {
  sandbox.renderAssistants();
  b.onclick();
  let prevented = false, stopped = false;
  const rightClick = () => b.oncontextmenu({ clientX: 12, clientY: 34, preventDefault: () => prevented = true,
    stopPropagation: () => stopped = true });
  const item = label => menu.find(item => item.label === label);
  await rightClick();
  assert.ok(prevented && stopped);
  assert.deepEqual(actions, [["chat", a.id]]); // Right click only reads the registry.
  assert.deepEqual(Array.from(menu, item => item.label || item.header),
    ["assistant.newChild", "assistant.edit", "assistant.folders", "项目 1", "assistant.addFolder", "wf.memory",
     "assistant.rename", "assistant.copyRef", "assistant.openFiles", "assistant.delete"]);
  assert.ok(item("wf.memory").sep && item("assistant.delete").sep && item("assistant.delete").danger);
  for (const label of ["assistant.edit", "wf.memory", "assistant.rename", "assistant.openFiles"]) await item(label).fn();
  await item("assistant.delete").fn(); // Cancelled; never touches the registry.
  await item("assistant.addFolder").fn(); // Picker cancelled.
  assert.deepEqual(actions.splice(0), [["chat", a.id], ["edit", a.id], ["memory", a.id],
    ["rename", a.id], ["title"], ["files", a.id]]);
  picked = "/work/extra";
  await item("assistant.addFolder").fn();
  await rightClick();
  assert.ok(item("extra"));
  assert.ok(item("项目 1").chev);
  item("项目 1").fn();
  assert.equal(menu[0].header, folder);
  item("assistant.openFolder").fn();
  await item("assistant.removeFolder").fn();
  assert.deepEqual(actions.splice(0), [["add", picked], ["notice", "assistant.folderAdded"], ["files", "abs:" + folder]]);
  approved = true;
  await item("assistant.removeFolder").fn();
  await rightClick();
  assert.ok(!item("项目 1") && item("extra"));
  assert.deepEqual(actions.splice(0), [["remove", folder], ["notice", "assistant.folderRemoved"]]);
  deleteOk = false;
  await item("assistant.delete").fn();
  assert.deepEqual(actions.splice(0), [["DELETE", "/workbench/domains/as-one"], ["notice", "assistant.deleteFailed"]]);
  deleteOk = true;
  await item("assistant.delete").fn();
  assert.deepEqual(actions, [["DELETE", "/workbench/domains/as-one"], ["reload"], ["title"]]);
  let finish;
  loadFolders = () => new Promise(resolve => { finish = resolve; });
  const pending = rightClick();
  assert.ok(item("assistant.addFolder").disabled);
  menu = null; // Dismissed before the response.
  finish({ repos });
  await pending;
  assert.equal(menu, null);
  loadFolders = async () => { throw new Error("unavailable"); };
  await rightClick();
  assert.ok(item("assistant.addFolder").disabled && item("assistant.edit"));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    subprocess.run(["node", "-e", script, str(FRONT / "app-assistants.js")], check=True)


def test_assistant_reopens_its_recorded_session_or_creates_and_records_one():
    seg = ASST[ASST.index("async function openAssistantById"):ASST.index("function assistantEngineOptions")]
    assert "const s = a.session ? termById(a.session) : null;" in seg
    assert seg.index("attachTerminal(s.id, s.engine") < seg.index("newHtmlSession(")
    assert "/settings" in seg and "model: a.model" in seg
    assert "assistantPatch(id, { session: sid })" in seg


def test_dialog_only_collects_name_prompt_and_default_engine():
    seg = ASST[ASST.index("async function openAssistantDialog"):]
    assert re.findall(r'\bname="([^\"]+)"', seg) == ["name", "role", "engine"]
    assert 'const payload = { name, role: el.role.value.trim(), engine: el.engine.value };' in seg
    assert 'kind: "assistant"' in seg
    assert 'document.createElement("dialog")' in seg and 'm.showModal()' in seg
    assert 'aria-labelledby' in seg and 'role="alert"' in seg
    assert '_arrSheet' not in seg and 'pickFolder' not in seg


def test_dialog_keeps_engine_with_actions_and_hint_linked():
    seg = ASST[ASST.index("async function openAssistantDialog"):]
    fields = seg.split('<div class="asst-fields">', 1)[1].split('<footer', 1)[0]
    footer = seg.split('<footer class="asst-foot">', 1)[1].split('</footer>', 1)[0]
    assert 'name="role"' in fields and 'name="engine"' not in fields
    assert 'name="engine"' in footer and 'type="submit"' in footer
    assert 'aria-describedby="asst-engine-hint"' in footer and 'id="asst-engine-hint"' in footer


def test_old_single_assistant_adoption_is_gone():
    assert "assistantAdopt" not in NAV and "assistantAdopt" not in CHAT
