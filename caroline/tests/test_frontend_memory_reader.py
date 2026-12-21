"""项目记忆阅读面：使用生产浮层、Markdown 与 CSS，不连接真实记忆或模型。"""
import os
from pathlib import Path
import re

import pytest
from frontend_i18n_js import BROWSER_SCRIPT
from frontend_context_webkit import webkit as native_webkit
import json
import sys

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]


def function(filename, name):
    source = (ROOT / "frontend" / filename).read_text()
    return re.search(r"(?:async )?function " + re.escape(name) + r"\(.*?\n}\n", source, re.S).group()


@pytest.fixture
def page():
    if sync_playwright is None:
        pytest.skip("需要 Playwright WebKit")
    with sync_playwright() as pw:
        browser = pw.webkit.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        page.set_content('<main id="main" style="height:100dvh;width:100%"></main>')
        page.add_style_tag(content=(ROOT / "frontend/style.css").read_text())
        page.add_script_tag(content=(ROOT / "frontend/vendor/markdown-it.min.js").read_text())
        source = (ROOT / "frontend/app-settings-memory.js").read_text()
        script = r'''
const md = window.markdownit({html:false});
let _wfSheet = null, _wfImgSel = null;
const _WF_XMARK = '×';
const memoryText = '## Project context\n\n' +
  '这是用于排版验证的示例项目。读者打开项目记忆，是为了理解背景、既定选择和仍然有效的边界。\n\n' +
  '正文使用完整段落，不让辅助说明打断阅读。桌面限制行宽，窄屏保留必要留白。\n\n' +
  '## Decisions & rejections\n\n- 直接展示完整项目正文，不保留独立摘要。\n- 不改写存储的项目记忆。\n\n' +
  '## Constraints & principles\n\n只读展示保留来源与更新时间，不把阅读窗口变成编辑表单。\n\n' +
  '已被排除的做法仍应说明原因，避免后续会话反复讨论同一个问题。\n\n' +
  '事实、判断和待确认事项分别描述，让读者知道哪些结论已有依据。\n\n' +
  '```text\n' + 'very-long-code-'.repeat(100) + '\n```\n\n' +
  '| 名称 | 说明 |\n| --- | --- |\n| 测试 | ' + 'unbroken'.repeat(60) + ' |\n\n' +
  '## Open questions\n\n继续核对真实阅读效果。\n\n' + ('长文滚动测试段落。\n\n'.repeat(20));
async function api(path) {
  if (path.startsWith('/workbench/project-memory?')) return {items:[{
    id:'project-memory-'+'long-id-'.repeat(30), path:'demo.md', updated:'2026-10-04',
    summary:'示例项目摘要。'.repeat(35)}]};
  return memoryText;
}
'''
        script += function("app-core.js", "escapeHtml")
        script += re.search(r"function _stripFm\(t\) \{[^\n]+", source).group()
        for name in ("wfCloseTaskSheet", "_wfSheetFit", "openFloatSheet"):
            script += function("app-panel-task-memo.js", name)
        for name in ("projectMemoryBodyHtml", "projectMemoryMetaText", "projectMemoryNotesHtml",
                     "projectMemoryReaderHtml", "projectMemoryReaderNav", "openWorkflowMemory"):
            script += function("app-settings-memory.js", name)
        page.add_script_tag(content=BROWSER_SCRIPT + '\n' + script)
        yield page
        browser.close()


@pytest.mark.desktop
@pytest.mark.parametrize("theme,width,height", [("dark", 1200, 900), ("light", 1200, 900),
                                                ("dark", 390, 844), ("light", 320, 640)])
def test_reader_layout_with_full_body_and_no_summary(page, theme, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.evaluate("theme => document.documentElement.dataset.theme=theme", theme)
    page.evaluate("openWorkflowMemory({id:'demo',name:'示例项目'})")
    state = page.evaluate('''() => {
      const sheet=document.querySelector('.wf-memory-sheet'), body=sheet.querySelector('.wf-sheet-body');
      const reader=sheet.querySelector('article'), prose=reader.querySelector('.wf-memory-body');
      const style=getComputedStyle(prose), r=sheet.getBoundingClientRect(), p=prose.getBoundingClientRect();
      return {x:r.x,y:r.y,right:r.right,bottom:r.bottom,width:p.width,top:p.top,
        font:parseFloat(style.fontSize),line:parseFloat(style.lineHeight),
        scroll:body.scrollHeight>body.clientHeight,overflow:body.scrollWidth>body.clientWidth+1,
        noSummary:!reader.querySelector('details, .wf-memory-capsule'),
        noDupHeading:!reader.querySelector('.wf-memory-heading'),
        article:reader.tagName,title:sheet.querySelector('.wf-sheet-title').textContent};
    }''')
    assert state["x"] >= 0 and state["y"] >= 0
    assert state["right"] <= width + 1 and state["bottom"] <= height + 1
    assert state["width"] <= 896 + 1
    assert state["width"] >= (760 if width >= 1000 else (500 if width > 600 else width - 86))
    assert abs(state["right"] - state["x"] - width) <= 1
    assert abs(state["bottom"] - state["y"] - height) <= 1
    assert page.locator('.wf-memory-sheet').evaluate('node => getComputedStyle(node).borderRadius') == '0px'
    assert page.locator('.wf-memory-view').evaluate('node => getComputedStyle(node).borderRadius') == '24px'
    assert page.locator('.wf-memory-chapters button').count() == 4
    assert state["font"] == 14.5 and state["line"] >= state["font"] * 1.6 - .1
    assert state["top"] < height / 2
    assert state["scroll"] and not state["overflow"]
    assert state["noSummary"] and state["noDupHeading"] and state["article"] == "ARTICLE" and state["title"] == "示例项目的记忆"
    assert page.locator('.wf-memory-body h2').first.inner_text() == "项目概况"
    # 长编号、代码块和表格仍不能制造整页横向滚动。
    assert page.locator('.wf-memory-source code').inner_text().startswith('project-memory-')
    assert page.locator('.wf-memory-capsule, .wf-memory-extras').count() == 0
    assert page.evaluate("document.querySelector('.wf-sheet-body').scrollWidth <= document.querySelector('.wf-sheet-body').clientWidth+1")
    page.evaluate("document.querySelector('.wf-sheet-body').scrollTop=0")
    artifact_dir = os.environ.get("DESK_MEMORY_READER_ARTIFACT_DIR")
    if artifact_dir:
        path = Path(artifact_dir)
        path.mkdir(parents=True, exist_ok=True)
        page.locator('.wf-memory-sheet').screenshot(path=str(path / f"reader-{theme}-{width}.png"))


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin', reason='原生 WebKit 仅限 macOS')
@pytest.mark.parametrize('theme,width', [('dark', 1200), ('light', 390)])
def test_native_reader_shows_freshness_and_item_states_and_records_reopen(native_webkit, theme, width):
    """页头时效、正文前的事项标注和带标记的正文都取自接口的 live；点「重开」只发一次请求并按返回重绘。"""
    markdown = (ROOT / 'frontend/vendor/markdown-it.min.js').read_text(encoding='utf-8')
    memory = (ROOT / 'frontend/app-settings-memory.js').read_text(encoding='utf-8')
    panel = (ROOT / 'frontend/app-panel-task-memo.js').read_text(encoding='utf-8')
    strip = next(line for line in memory.splitlines() if line.startswith('function _stripFm('))
    xmark = next(line for line in panel.splitlines() if line.startswith('const _WF_XMARK ='))
    production = ''.join(function(file, name) for file, names in [
        ('app-core.js', ['escapeHtml']),
        ('app-panel-task-memo.js', ['wfCloseTaskSheet', '_wfSheetFit', 'openFloatSheet']),
        ('app-settings-memory.js', ['projectMemoryBodyHtml', 'projectMemoryMetaText', 'projectMemoryNotesHtml',
                                   'projectMemoryReaderHtml', 'projectMemoryReaderNav', 'openWorkflowMemory']),
    ] for name in names)
    script = markdown + '\n' + strip + '\n' + xmark + '\n' + production + r'''
const md=window.markdownit({html:false});
let _wfSheet=null,_wfImgSel=null,pActive=null;
const posts=[];
const live=(closed)=>({
 freshness:{state:'pending',unread:12,processing:'idle',reason:'',
            generated:'2026-12-21T17:05:40+08:00',covered_ts:'2026-12-21T16:55:05+08:00'},
 claims_state:'ok',
 claims:{body:'## 项目概况\n\n背景。\n\n## 待你处理\n\n- '+(closed?'〔已办结：第 445 轮记录〕 ':'')+'**批准重启**：是否重启后端。',
  changes:closed?[{id:'m_ab12',title:'批准重启',state:'closed',basis:'第 445 轮记录'}]:[],
  overflow:[{id:'m_cd34',title:'验收<审批卡>',state:'open',basis:''}],recent:[],counts:{}}});
async function api(path,opts){
 if(path.startsWith('/workbench/project-memory?'))
  return {items:[{id:'project-memory-demo',path:'demo.md',updated:'2026-12-21',live:live(true)}]};
 if(path==='/workbench/project-memory/claim'){posts.push(JSON.parse(opts.body));return {ok:true,live:live(false)};}
 return '## 项目概况\n\n文件原文。';
}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
async function run(){
 const main=document.querySelector('#main'),chat=document.querySelector('#chat');
 main.style.cssText='position:absolute;inset:0;display:flex';chat.style.width='100%';
 pActive={el:chat};
 await openWorkflowMemory({id:'demo',name:'示例项目'});await frame();
 const sheet=document.querySelector('.wf-memory-sheet'),body=sheet.querySelector('.wf-sheet-body');
 const text=sel=>sheet.querySelector(sel).textContent;
 assert(text('.wf-memory-meta')==='更新于 12-21 17:05 · 新增 12 条待整理','freshness in header: '+text('.wf-memory-meta'));
 let rows=sheet.querySelectorAll('.wf-memory-notes li');
 assert(rows.length===2,'two noted items');
 assert(rows[0].textContent.includes('已办结')&&rows[0].textContent.includes('第 445 轮记录'),'settled row with basis');
 assert(rows[1].querySelector('b').textContent==='验收<审批卡>','title is escaped, not parsed');
 assert(rows[1].querySelector('button').textContent==='确认办结','open item can be confirmed');
 assert(text('.wf-memory-body').includes('〔已办结：第 445 轮记录〕'),'marked body from the backend');
 assert(!text('.wf-memory-body').includes('文件原文'),'raw file is not shown when a marked body exists');
 assert(sheet.querySelectorAll('.wf-memory-chapters').length===1,'one navigation');
 assert(sheet.querySelectorAll('.wf-memory-chapters button').length===2,'chapters follow the marked body');
 const notes=sheet.querySelector('.wf-memory-notes'),button=rows[0].querySelector('button[data-action=reopen]');
 assert(getComputedStyle(notes).backgroundColor==='rgba(0, 0, 0, 0)','notes carry no card background');
 assert(button.getBoundingClientRect().right<=notes.getBoundingClientRect().right+1,'action stays inside the paper');
 assert(body.scrollWidth<=body.clientWidth+1,'no horizontal overflow');
 button.click();button.click();
 for(let i=0;i<20&&sheet.querySelectorAll('.wf-memory-notes li').length!==1;i++)await frame();
 assert(JSON.stringify(posts)===JSON.stringify([{domain:'demo',id:'m_ab12',action:'reopen'}]),'one request: '+JSON.stringify(posts));
 rows=sheet.querySelectorAll('.wf-memory-notes li');
 assert(rows.length===1&&!text('.wf-memory-body').includes('已办结'),'repainted from the response');
 assert(sheet.querySelectorAll('.wf-memory-chapters').length===1,'navigation is not duplicated');
}
'''
    native_webkit('<main id="main"><div id="chat" style="height:100%"></div></main>', script,
                  width=width, height=844, theme=theme)


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin', reason='原生 WebKit 仅限 macOS')
@pytest.mark.parametrize('theme,width,height,split', [
    ('dark', 1440, 900, False), ('dark', 1200, 900, True), ('light', 1200, 900, True),
    ('dark', 390, 844, False), ('light', 320, 640, False),
])
def test_native_reader_fullscreen_chapters_and_resize(native_webkit, theme, width, height, split):
    markdown = (ROOT / 'frontend/vendor/markdown-it.min.js').read_text(encoding='utf-8')
    memory = (ROOT / 'frontend/app-settings-memory.js').read_text(encoding='utf-8')
    panel = (ROOT / 'frontend/app-panel-task-memo.js').read_text(encoding='utf-8')
    strip = next(line for line in memory.splitlines() if line.startswith('function _stripFm('))
    xmark = next(line for line in panel.splitlines() if line.startswith('const _WF_XMARK ='))
    production = ''.join(function(file, name) for file, names in [
        ('app-core.js', ['escapeHtml']),
        ('app-panel-task-memo.js', ['wfCloseTaskSheet', '_wfSheetFit', 'openFloatSheet']),
        ('app-settings-memory.js', ['projectMemoryBodyHtml', 'projectMemoryMetaText', 'projectMemoryNotesHtml',
                                   'projectMemoryReaderHtml', 'projectMemoryReaderNav', 'openWorkflowMemory']),
    ] for name in names)
    script = markdown + '\n' + strip + '\n' + xmark + '\n' + production + '\nconst split=' + json.dumps(split) + ';\n' + r'''
const md=window.markdownit({html:false});
let _wfSheet=null,_wfImgSel=null,pActive=null;
let text='## 项目概况\n\n示例正文。\n\n'+('连续正文。\n\n'.repeat(30))+
 '## 等你决定\n\n等待选择。\n\n'+('长文。\n\n'.repeat(30))+
 '## 风险与问题\n\n最后一节。\n\n'+('尾段。\n\n'.repeat(25))+
 '\n```text\n'+('long-code-'.repeat(120))+'\n```';
let fail=false;
async function api(path){
 if(fail)throw Error('fixture');
 return path.startsWith('/workbench/project-memory?')?{items:[{id:'fixture',path:'demo.md',updated:'2026-12-10'}]}:text;
}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
async function run(){
 const main=document.querySelector('#main'),chat=document.querySelector('#chat');
 if(split){main.style.cssText='position:absolute;left:180px;top:40px;width:1020px;height:860px;display:flex';chat.style.width='60%';}
 else{main.style.cssText='position:absolute;inset:0;display:flex';chat.style.width='100%';}
 pActive={el:chat};
 const opener=document.querySelector('#opener');opener.focus();
 await openWorkflowMemory({id:'demo',name:'示例项目'});await frame();
 const sheet=document.querySelector('.wf-memory-sheet'),body=sheet.querySelector('.wf-sheet-body');
 const checkFit=()=>{
  const a=sheet.getBoundingClientRect(),b=chat.getBoundingClientRect();
  for(const key of ['x','y','width','height'])assert(Math.abs(a[key]-b[key])<1,'chat bounds '+key);
 };
 checkFit();
 assert(getComputedStyle(sheet).borderRadius==='0px','fullscreen shell unchanged');
 assert(getComputedStyle(sheet.querySelector('.wf-memory-view')).borderRadius==='24px','rounded document');
 assert(!sheet.querySelector('.wf-memory-heading'),'no redundant heading inside paper');
 assert(sheet.querySelector('.wf-sheet-title').textContent==='示例项目的记忆','assistant memory title in header');
 assert(sheet.querySelector('.wf-memory-meta').textContent==='更新于 2026-12-10','updated meta in header');
 if(!split&&window.innerWidth>=1200){
  const paperRect=sheet.querySelector('.wf-memory-view').getBoundingClientRect();
  const titleRect=sheet.querySelector('.wf-sheet-title').getBoundingClientRect();
  const closeRect=sheet.querySelector('.wf-sheet-x').getBoundingClientRect();
  const firstTab=sheet.querySelector('.wf-memory-chapters button');
  const firstRange=document.createRange();firstRange.selectNodeContents(firstTab);
  const firstTextRect=firstRange.getBoundingClientRect();
  assert(Math.abs(paperRect.width-896)<=1,'wide paper is 56rem');
  assert(Math.abs(titleRect.left-paperRect.left)<=1,'header left aligns with paper');
  assert(Math.abs(closeRect.right-paperRect.right)<=1,'close right aligns with paper');
  assert(Math.abs(firstTab.getBoundingClientRect().left-paperRect.left)<=1,'chapter hit area aligns with paper');
  assert(Math.abs(firstTextRect.left-paperRect.left-16)<=1.5,'chapter label stays inside paper edge');
 }
 assert(getComputedStyle(sheet).backdropFilter==='none','opaque paper');
 assert(body.scrollHeight>body.clientHeight,'body scrolls');
 assert(body.scrollWidth<=body.clientWidth+1,'no horizontal overflow');
 assert(sheet.querySelectorAll('.wf-memory-chapters button').length===3,'all chapters');
 const tab=sheet.querySelector('.wf-memory-chapters button'),tabStyle=getComputedStyle(tab);
 assert(tabStyle.borderRadius==='0px','rectangular Carbon chapters');
 assert(tabStyle.height==='40px','chapter height');
 assert(tabStyle.borderBottomWidth==='2px','straight chapter underline');
 assert(tabStyle.borderBottomColor==='rgb(45, 108, 219)','underline matches send button blue');
 assert(tabStyle.backgroundColor==='rgba(0, 0, 0, 0)','tab background stays transparent');
 assert(tab.textContent==='概况'&&tab.getAttribute('aria-label')==='项目概况','short label with full accessible name');
 const headerStyle=getComputedStyle(sheet.querySelector('.wf-sheet-head'));
 assert(headerStyle.backgroundColor==='rgba(0, 0, 0, 0)','no full-width header panel');
 assert(headerStyle.paddingTop==='12px'&&headerStyle.paddingBottom==='12px','compact header spacing');
 assert(getComputedStyle(sheet.querySelector('.wf-memory-chapters')).backgroundColor==='rgba(0, 0, 0, 0)',
   'no navigation panel');
 assert(getComputedStyle(sheet).backgroundColor===getComputedStyle(body).backgroundColor,
   'header canvas matches reading area');
 const title=sheet.querySelector('.wf-sheet-title'),meta=sheet.querySelector('.wf-memory-meta');
 const closeBtn=sheet.querySelector('.wf-sheet-x'),closeSvg=closeBtn.querySelector('svg');
 const textCenter=node=>{
  const range=document.createRange();range.selectNodeContents(node);
  const r=range.getBoundingClientRect();return r.top+r.height/2;
 };
 const boxCenter=node=>{const r=node.getBoundingClientRect();return r.top+r.height/2;};
 if(window.innerWidth>350){
  assert(Math.abs(textCenter(title)-textCenter(meta))<=1.5,'title and update text center aligned');
  assert(closeSvg,'close icon renders SVG');
  assert(getComputedStyle(closeBtn).paddingLeft==='0px','close button has no UA horizontal padding');
  assert(Math.abs(boxCenter(closeSvg)-boxCenter(closeBtn))<=0.25,'close icon centered in button');
  assert(Math.abs(boxCenter(closeSvg)-textCenter(meta))<=0.75,'close icon and update text aligned');
 }
 assert(document.activeElement===sheet.querySelector('.wf-sheet-x'),'close focused');
 const nav=sheet.querySelector('.wf-memory-chapters'),navTop=nav.getBoundingClientRect().top;
 const checkJoin=()=>assert(Math.abs(body.getBoundingClientRect().top-nav.getBoundingClientRect().bottom-12)<1,
  'persistent gap between navigation and scrolling paper');
 checkJoin();
 nav.lastElementChild.click();await frame();
 assert(body.scrollTop>100,'chapter jumps');
 assert(nav.querySelector('[aria-current]').textContent==='风险与问题','active chapter');
 assert(Math.abs(nav.getBoundingClientRect().top-navTop)<1,'fixed navigation');
 checkJoin();
 const firstButton=nav.firstElementChild,paper=sheet.querySelector('.wf-memory-view');
 assert(firstButton.getBoundingClientRect().left>=paper.getBoundingClientRect().left-1,'chapter hover never protrudes');
 body.scrollTop+=60;await frame();checkJoin();
 assert(sheet.querySelectorAll('.wf-memory-body h2').length===3,'complete body retained');
 if(split){chat.style.width='45%';await frame();checkFit();}
 document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 assert(!document.querySelector('.wf-memory-sheet'),'escape closes');
 assert(document.activeElement===opener,'focus restored');
 await openWorkflowMemory({id:'demo',name:'重开'});await frame();
 assert(document.querySelector('.wf-sheet-body').scrollTop===0,'reopen at start');
 document.querySelector('.wf-sheet-x').click();
 assert(!document.querySelector('.wf-memory-sheet'),'close button');
 wfCloseTaskSheet();
 text='只有正文，没有章节标题。';
 await openWorkflowMemory({id:'demo',name:'无标题'});
 assert(document.querySelector('.wf-memory-chapters').hidden,'empty navigation hidden');
 wfCloseTaskSheet();
 const savedApi=api,pending=[];
 api=path=>new Promise(resolve=>pending.push({path,resolve}));
 const oldLoad=openWorkflowMemory({id:'old',name:'旧项目'});
 wfCloseTaskSheet();
 const newLoad=openWorkflowMemory({id:'new',name:'新项目'});
 pending[1].resolve({items:[{id:'new',path:'new.md'}]});await frame();
 pending[2].resolve('## 项目概况\n\n新正文');await newLoad;
 pending[0].resolve({items:[{id:'old',path:'old.md'}]});await oldLoad;
 assert(pending.length===3,'closed reader does not fetch body');
 assert(document.querySelector('.wf-sheet-title').textContent==='新项目的记忆','late response isolated');
 assert(document.querySelector('.wf-memory-body').textContent.includes('新正文'),'late body isolated');
 wfCloseTaskSheet();api=savedApi;
 text='## 第一节\n\n很短。\n\n## 最后一节\n\n很短。';
 const stage=document.createElement('div');stage.id='main-stage';
 stage.style.cssText='height:100%;flex:none;width:'+chat.style.width;
 main.insertBefore(stage,chat);stage.appendChild(chat);chat.style.display='none';
 await openWorkflowMemory({id:'hidden',name:'隐藏会话'});await frame();
 const fallback=document.querySelector('.wf-memory-sheet').getBoundingClientRect(),sr=stage.getBoundingClientRect();
 assert(Math.abs(fallback.width-sr.width)<1&&Math.abs(fallback.left-sr.left)<1,'hidden session uses left stage');
 const shortNav=document.querySelector('.wf-memory-chapters');shortNav.lastElementChild.click();await frame();
 assert(shortNav.querySelector('[aria-current]').textContent==='最后一节','short final chapter current');
 wfCloseTaskSheet();pActive=null;
 await openWorkflowMemory({id:'none',name:'无会话'});await frame();
 assert(Math.abs(document.querySelector('.wf-memory-sheet').getBoundingClientRect().width-sr.width)<1,'no session excludes app side');
 wfCloseTaskSheet();
 fail=true;await openWorkflowMemory({id:'demo',name:'失败'});
 assert(document.querySelector('.wf-memory-view').textContent.includes('失败'),'visible load error');
 wfCloseTaskSheet();
 const regular=openFloatSheet({title:'普通任务'}).sheet;
 assert(!regular.classList.contains('wf-memory-sheet'),'task unchanged');
 assert(getComputedStyle(regular).borderRadius==='16px','task retains corners');
 wfCloseTaskSheet();
}
'''
    native_webkit('<main id="main"><section id="chat" class="hs-page" style="height:100%;flex:none">'
                  '<button id="opener">查看记忆</button></section><aside style="flex:1">右侧应用</aside></main>',
                  script, width, height, theme)


@pytest.mark.desktop
def test_reader_shell_keyboard_close(page):
    page.evaluate("openWorkflowMemory({id:'demo',name:'示例项目'})")
    assert page.locator('.wf-memory-extras').count() == 0
    page.keyboard.press("Escape")
    assert page.locator('.wf-sheet').count() == 0


def test_fullscreen_reader_has_scoped_layout_and_chapter_navigation():
    source = (ROOT / 'frontend/app-settings-memory.js').read_text(encoding='utf-8')
    css = (ROOT / 'frontend/style.css').read_text(encoding='utf-8')
    assert 'back.classList.add("wf-memory-back")' in source
    assert 'new ResizeObserver(fit)' in source and 'observer.disconnect()' in source
    assert 'if (!back.isConnected) return;' in source
    assert 'projectMemoryReaderNav(sheet, body)' in source
    assert '.wf-sheet-back.wf-memory-back { padding: 0;' in css
    sheet_rule = re.search(r'\.wf-sheet\.wf-memory-sheet \{([^}]+)\}', css).group(1)
    assert 'width: 100%; height: 100%; max-height: 100%;' in sheet_rule
    assert '--wf-memory-max: 56rem;' in sheet_rule
    paper = re.search(r'\.wf-memory-view \{([^}]+)\}', css).group(1)
    assert 'border-radius: 24px;' in paper
    assert 'max-width: var(--wf-memory-max);' in paper
    chapter = re.search(r'\.wf-memory-chapters button \{([^}]+)\}', css).group(1)
    assert 'border-radius: 0;' in chapter and 'height: 40px;' in chapter
    assert '--memory-header-accent: #2d6cdb;' in sheet_rule
    assert 'border-bottom-color: var(--memory-header-accent);' in css
    assert '.wf-memory-chapters button::before' not in css
    assert '@container memory-reader (max-width: 350px)' in css
    head_rule = re.search(r'\.wf-memory-sheet \.wf-sheet-head \{([^}]+)\}', css).group(1)
    assert 'padding: 12px max(' in head_rule and 'background: transparent;' in head_rule
    assert 'background: var(--surface-inset);' in sheet_rule
    assert '--memory-header-bg' not in css
    body_rule = re.search(r'\.wf-memory-sheet \.wf-sheet-body \{([^}]+)\}', css).group(1)
    assert 'margin-top: 12px;' in body_rule and 'padding: 0 var(--wf-memory-gutter)' in body_rule
    assert '/ 2 - 16px)' not in css
    assert 'button.setAttribute("aria-label", fullLabel)' in source


@pytest.mark.desktop
def test_reader_fills_only_chat_lane_and_tracks_split_resize(page):
    page.evaluate('''() => {
      const main=document.querySelector('#main');
      main.style.cssText='position:absolute;left:200px;top:40px;width:1000px;height:860px;display:flex';
      main.innerHTML='<section class="hs-page" style="width:60%;height:100%;flex:none"><button id="opener">入口</button></section>'+
        '<aside style="flex:1">右侧应用</aside>';
      window.pActive={el:main.firstElementChild};
      document.querySelector('#opener').focus();
    }''')
    page.evaluate("openWorkflowMemory({id:'demo',name:'示例项目'})")
    assert page.locator('.wf-memory-sheet').bounding_box() == page.locator('.hs-page').bounding_box()
    assert page.locator('.wf-sheet-x').evaluate('node => node === document.activeElement')
    page.evaluate("pActive.el.style.width='45%'")
    page.wait_for_function("Math.abs(document.querySelector('.wf-memory-sheet').getBoundingClientRect().width-450)<1")
    assert page.locator('.wf-memory-sheet').bounding_box() == page.locator('.hs-page').bounding_box()
    page.locator('.wf-memory-chapters button').last.click()
    page.wait_for_function("document.querySelector('.wf-sheet-body').scrollTop>100")
    assert page.locator('.wf-memory-chapters button[aria-current]').inner_text() == '待确认问题'
    page.keyboard.press('Escape')
    assert page.locator('.wf-memory-sheet').count() == 0
    assert page.locator('#opener').evaluate('node => node === document.activeElement')


@pytest.mark.desktop
def test_closed_reader_does_not_take_over_new_reader(page):
    page.evaluate('''() => {
      window.pendingMemory=[];
      api=path=>new Promise(resolve=>pendingMemory.push({path,resolve}));
      openWorkflowMemory({id:'first',name:'旧项目'});
      wfCloseTaskSheet();
      openWorkflowMemory({id:'second',name:'新项目'});
      pendingMemory[1].resolve({items:[{id:'new',path:'new.md'}]});
    }''')
    page.wait_for_function('pendingMemory.length === 3')
    page.evaluate("pendingMemory[2].resolve('## 项目概况\\n\\n新正文')")
    page.wait_for_function("document.querySelector('.wf-sheet-title')?.textContent==='新项目的记忆' && document.querySelector('.wf-memory-body')?.textContent.includes('新正文')")
    page.evaluate('pendingMemory[0].resolve({items:[]})')
    assert page.locator('.wf-sheet-title').inner_text() == '新项目的记忆'
    assert page.locator('.wf-memory-chapters button').count() == 1


@pytest.mark.desktop
def test_reader_style_does_not_change_regular_task_sheet(page):
    page.evaluate("openFloatSheet({title:'普通任务'})")
    regular = page.locator('.wf-sheet').bounding_box()
    assert regular["width"] == 720
    assert page.locator('.wf-memory-sheet').count() == 0
    assert page.locator('.wf-sheet-body').evaluate("node => getComputedStyle(node).paddingLeft") == "16px"
    page.locator('.wf-sheet-x').click()
    assert page.locator('.wf-sheet').count() == 0
