"""Notepad navigation uses synthetic notes, never the installed user's store."""
import json
from pathlib import Path
import re
import subprocess

import pytest
from frontend_context_webkit import webkit, pytestmark as native_webkit  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "frontend/pages/notepad.html").read_text(encoding="utf-8")


def test_clicking_selected_note_still_opens_detail():
    handler = re.search(r"el\('noteList'\)\.addEventListener\('click', e => \{.*?\n\}\);", SOURCE, re.S).group()
    script = """
let activeId = 'demo', level = 'list', saves = 0;
const item = {dataset: {id: 'demo'}};
const el = () => ({addEventListener: (_, fn) => fn({target: {closest: () => item}})});
const save = () => saves++;
const renderList = () => {}, renderEditor = () => {};
const mGo = value => level = value;
""" + re.search(r"function openNote\(id\) \{.*?\n\}", SOURCE, re.S).group() + "\n" + handler + "\nif (level !== 'note') throw Error('selected note did not open');"
    subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)


@pytest.fixture
def page():
    pw_module = pytest.importorskip("playwright.sync_api")
    with pw_module.sync_playwright() as pw:
        browser = pw.webkit.launch()
        page = browser.new_page(viewport={"width": 700, "height": 900})
        writes = []

        def route(request):
            if "/workbench/notepad" in request.request.url:
                if request.request.method != "GET":
                    writes.append(request.request.post_data_json)
                request.fulfill(json={"notes": [
                    {"id": "demo", "content": "示例备忘录\n用于导航测试的正文", "updated": "2026-10-08T10:00:00Z"},
                    {"id": "other", "content": "另一篇示例\n第二篇正文", "updated": "2026-10-07T10:00:00Z"},
                ], "activeId": "demo", "folders": []})
            else:
                request.fulfill(body=SOURCE, content_type="text/html")

        page.route("http://notepad.test/**", route)
        page.writes = writes
        yield page
        browser.close()


def open_notepad(page, width=700, compact=False, stored=False):
    page.set_viewport_size({"width": width, "height": 900})
    if stored:
        page.add_init_script("""
localStorage.setItem('notepad_thinking_list_collapsed', '1');
localStorage.setItem('notepad_thinking_list_w', '400');
""")
    page.goto("http://notepad.test/notepad")
    if compact:
        page.evaluate("window.postMessage({type:'caroline-layout',mode:'compact'}, location.origin)")
        page.wait_for_function("document.documentElement.dataset.layout === 'compact'")
    page.wait_for_function("document.querySelectorAll('.note-item').length === 2")


def assert_single_pane(page, selector):
    pane = page.locator(selector)
    assert pane.is_visible()
    rect = pane.bounding_box()
    assert rect["width"] > page.viewport_size["width"] - 2
    assert rect["x"] >= 0 and rect["x"] + rect["width"] <= page.viewport_size["width"] + 1
    for other in (".list-pane", ".editor-pane"):
        if other != selector:
            assert not page.locator(other).is_visible()


def test_folder_sidebar_is_gone():
    for marker in ('class="sidebar"', 'btnNewFolder', 'mBackFolders', 'side-row', 'stackSearchInput'):
        assert marker not in SOURCE
    # 文件夹仍随数据透传，任务备忘和记忆输入依赖它。
    assert "body: JSON.stringify({ notes, activeId, folders" in SOURCE


@pytest.mark.desktop
@native_webkit
@pytest.mark.parametrize('stored', [False, True])
def test_narrow_desktop_iframe_fits_two_panes_and_restores_width(webkit, stored):
    preferences = {'notepad_thinking_list_w': '400'} if stored else {}
    mock = """<script>
const prefs = new Map(Object.entries(PREFERENCES));
Object.defineProperty(window,'localStorage',{value:{get length(){return prefs.size},
    key:i=>[...prefs.keys()][i],getItem:k=>prefs.get(k)||null,setItem:(k,v)=>prefs.set(k,String(v))}});
window.fetch=async()=>({ok:true,json:async()=>({notes:[
    {id:'demo',content:'标题\\n正文',updated:'2026-10-08T10:00:00Z'}],activeId:'demo',folders:[]})});
</script>""".replace('PREFERENCES', json.dumps(preferences))
    source = json.dumps(SOURCE.replace('<script>', mock + '<script>', 1)).replace('</', '<\\/')
    webkit("""<div id="host" style="display:flex;width:900px;height:600px">
      <div id="global-sidebar" style="flex:none;width:212px"></div>
      <iframe id="notes" style="border:0;flex:1;min-width:0"></iframe></div>""", r"""
const appSource=SOURCE, saved=PREFERENCES;
const iframe=document.querySelector('#notes'), host=document.querySelector('#host');
const sidebar=document.querySelector('#global-sidebar');
const assert=(ok,message)=>{if(!ok)throw Error(message)};
async function until(test,label){
 for(let i=0;i<60;i++){if(test())return;await new Promise(r=>setTimeout(r,25));}
 throw Error(label);
}
async function run(){
 iframe.srcdoc=appSource;
 const el=s=>iframe.contentDocument.querySelector(s);
 const stacked=()=>el('.app')?.classList.contains('stack-layout');
 const rect=s=>el(s).getBoundingClientRect();
 const at=(width,stack)=>iframe.contentWindow.innerWidth===width && stacked()===stack;
 const checkTwo=width=>{
  const list=rect('.list-pane'), editor=rect('.editor-pane');
  assert(list.width>=220&&editor.width>=319.95,'two useful column widths');
  assert(Math.abs(editor.right-width)<0.1,'columns fit inside iframe');
  assert(el('.editor-head').scrollWidth<=el('.editor-head').clientWidth+1,'editing controls fit');
  assert(el('#editor').textContent.includes('正文'),'current note retained');
 };
 sidebar.style.width='359px';
 await until(()=>el('.note-item')&&at(541,false),'541px desktop should not stack');
 checkTwo(541);
 sidebar.style.width='361px';
 await until(()=>at(539,true),'insufficient width should stack');
 assert(rect('.list-pane').width===539&&rect('.editor-pane').width===0,'one pane in stacked layout');
 el('.note-item').click();
 assert(rect('.editor-pane').width===539&&rect('.list-pane').width===0,'note can be opened in stack');
 sidebar.style.width='212px';
 await until(()=>at(688,false),'wider host returns to two panes');
 checkTwo(688);
 host.style.width='1200px'; sidebar.style.width='0';
 const w=iframe.contentWindow, key='notepad_thinking_list_w';
 await until(()=>at(1200,false)&&rect('.list-pane').width===Number(saved[key]||280),'restore preferred width');
 assert(w.localStorage.getItem(key)===(saved[key]||null),'layout must not change stored preference');
}
""".replace('SOURCE', source, 1).replace('PREFERENCES', json.dumps(preferences), 1), 1200, 800)


@pytest.mark.desktop
@pytest.mark.parametrize("width,compact,stored", [(390, False, False), (700, True, False),
                                                 (900, True, False), (700, True, True)])
def test_stacked_layout_switches_list_and_note(page, width, compact, stored):
    open_notepad(page, width, compact, stored)
    if page.locator(".editor-pane").is_visible():
        page.locator("#mBackList").click()
    assert_single_pane(page, ".list-pane")
    page.locator('.note-item[data-id="demo"]').click()
    assert_single_pane(page, ".editor-pane")
    assert "用于导航测试的正文" in page.locator("#editor").inner_text()
    assert not page.locator("#btnListToggle").is_visible()
    page.locator("#mBackList").click()
    assert_single_pane(page, ".list-pane")


@pytest.mark.desktop
def test_compact_layout_arrives_before_notes_load(page):
    pending = []
    page.route("**/workbench/notepad?*", lambda route: pending.append(route))
    page.goto("http://notepad.test/notepad", wait_until="domcontentloaded")
    page.evaluate("window.postMessage({type:'caroline-layout',mode:'compact'}, location.origin)")
    page.wait_for_function("document.documentElement.dataset.layout === 'compact'")
    assert len(pending) == 1
    pending[0].fulfill(json={"notes": [{"id": "demo", "content": "示例标题\n延迟加载正文",
                                     "updated": "2026-10-08T10:00:00Z"}], "folders": []})
    page.wait_for_function("document.querySelectorAll('.note-item').length === 1")
    assert_single_pane(page, ".editor-pane")
    assert "延迟加载正文" in page.locator("#editor").inner_text()


@pytest.mark.desktop
def test_list_toggle_and_host_round_trip_preserve_selection(page):
    open_notepad(page, 1200, False, True)
    assert not page.locator(".list-pane").is_visible()
    assert page.locator(".editor-pane").is_visible()
    page.locator("#btnListToggle").click()
    assert page.locator(".list-pane").is_visible()
    assert page.locator(".list-pane").bounding_box()["width"] == 400
    page.evaluate("window.postMessage({type:'caroline-layout',mode:'compact'}, location.origin)")
    page.wait_for_function("document.documentElement.dataset.layout === 'compact'")
    assert_single_pane(page, ".editor-pane")
    page.locator("#mBackList").click()
    assert_single_pane(page, ".list-pane")
    page.evaluate("window.postMessage({type:'caroline-layout',mode:'main'}, location.origin)")
    page.wait_for_function("document.documentElement.dataset.layout === 'main'")
    assert page.locator(".list-pane").is_visible() and page.locator(".editor-pane").is_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_function("document.querySelector('.app').classList.contains('stack-layout')")
    assert_single_pane(page, ".list-pane")
    page.locator('.note-item[data-id="demo"]').click()
    assert_single_pane(page, ".editor-pane")
    assert "用于导航测试的正文" in page.locator("#editor").inner_text()


@pytest.mark.desktop
def test_trash_round_trip_keeps_folder_field(page):
    open_notepad(page, 1200)
    page.locator('.note-item[data-id="other"]').click()
    page.locator("#btnDelete").click()
    page.wait_for_function("document.querySelectorAll('.note-item').length === 1")
    page.locator("#btnTrash").click()
    assert page.locator("#trashHead").is_visible()
    assert page.locator('.note-item[data-id="other"]').is_visible()
    assert page.locator("#editor").get_attribute("contenteditable") == "false"
    page.locator("#btnRestore").click()
    page.wait_for_function("document.querySelectorAll('.note-item').length === 2")
    assert page.locator("#listHead").is_visible() and not page.locator("#btnTrash").is_visible()
    page.wait_for_timeout(400)
    last = page.writes[-1]
    assert [n["id"] for n in last["notes"]] == ["demo", "other"]
    assert not any(n.get("deleted") for n in last["notes"])
    assert last["folders"] == []


@pytest.mark.desktop
def test_navigation_does_not_change_note_content(page):
    open_notepad(page, 390)
    page.locator('.note-item[data-id="other"]').click()
    page.locator("#mBackList").click()
    page.locator('.note-item[data-id="demo"]').click()
    page.wait_for_timeout(300)
    assert all([n["content"] for n in write["notes"]] ==
               ["示例备忘录\n用于导航测试的正文", "另一篇示例\n第二篇正文"] for write in page.writes)
