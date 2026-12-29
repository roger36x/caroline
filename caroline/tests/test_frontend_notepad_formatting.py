"""Formatting tests use synthetic notes and a mocked API, never a user's store."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'caroline/lib'))
SOURCE = (ROOT / 'frontend/pages/notepad.html').read_text(encoding='utf-8')


def test_toolbar_and_safe_storage_contract():
    for command in ('bold', 'heading', 'italic', 'underline', 'strikeThrough', 'insertUnorderedList', 'todo'):
        assert f'data-format="{command}"' in SOURCE
    assert 'richContent.text === (n.content || \'\')' in SOURCE
    assert "template.innerHTML = html" in SOURCE
    assert "target.appendChild(clean(child))" in SOURCE
    assert "ev.clipboardData.getData('text/plain')" in SOURCE
    assert "'drop', ev => ev.preventDefault()" in SOURCE
    script = '\n'.join(re.findall(r'<script>(.*?)</script>', SOURCE, re.S))
    result = subprocess.run(['node', '--check'], input=script, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_format_icons_use_paths_instead_of_font_glyphs():
    import xml.etree.ElementTree as ET
    buttons = re.findall(r'<button[^>]+data-format="([^"]+)"[^>]*>(.*?)</button>', SOURCE, re.S)
    assert len(buttons) == 7
    for command, markup in buttons:
        svg = ET.fromstring(markup)
        assert svg.tag == 'svg', command
        assert svg.attrib['viewBox'] == '0 0 32 32'
        assert svg.attrib['aria-hidden'] == 'true'
        assert not ''.join(svg.itertext()).strip(), command
        assert svg.findall('.//path'), command
        assert not svg.findall('.//text')
    assert '.format-tools .tb-btn svg { width:15px; height:15px;' in SOURCE
    assert 'stroke-width:2.25;' in SOURCE
    assert 'stroke-linecap:round; stroke-linejoin:round;' in SOURCE


def test_italic_stem_is_inset_and_flat_capped():
    import xml.etree.ElementTree as ET
    markup = re.search(r'<button[^>]+data-format="italic"[^>]*>(.*?)</button>', SOURCE, re.S).group(1)
    paths = ET.fromstring(markup).findall('.//path')
    assert len(paths) == 2
    assert paths[0].attrib == {'d': 'M19.6 4.25l-7.2 23.5', 'stroke-linecap': 'butt'}
    assert paths[1].attrib['d'] == 'M11.5 3.5h12.6M7.9 28.5h12.6'


def test_optional_styles_survive_backend_save_load(tmp_path):
    import notepad_store
    note = {'id': 'sample', 'content': '标题\n正文', 'richContent': {
        'version': 1, 'text': '标题\n正文', 'html': '<div>标题</div><div><b>正文</b></div>'}}
    assert not notepad_store.save(str(tmp_path), {'notes': [note], 'activeId': 'sample'})
    assert notepad_store.load(str(tmp_path))['notes'] == [note]


MOCK = '''<script>
const data = new Map();
Object.defineProperty(window,'localStorage',{value:{get length(){return data.size},key:i=>[...data.keys()][i],getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,String(v)),removeItem:k=>data.delete(k)}});
window.savedWrites=[];
window.fetch=async (url,opts)=>{
 if(opts && opts.method==='POST') {window.storedDoc=JSON.parse(opts.body);savedWrites.push(window.storedDoc);}
 return {ok:true,json:async()=>JSON.parse(JSON.stringify(window.storedDoc||{notes:[{id:'sample',content:'示例标题\\n格式测试正文\\n末行',updated:'2026-11-16T00:00:00Z'}],activeId:'sample',folders:[]}))};
};
</script>'''

CHECKS = r'''
window.addEventListener('load',async()=>{
 const errors=[], passed=[];
 const check=(name,fn)=>{try{fn();passed.push(name)}catch(e){errors.push(name+': '+e.message)}};
 const assert=(value,message)=>{if(!value)throw Error(message)};
 for(let i=0;i<50 && !notepadLoaded;i++)await new Promise(r=>setTimeout(r,10));
 const ed=el('editor');
 function reset(text='示例标题\n格式测试正文\n末行'){
  notes=[{id:'sample',content:text,updated:'2026-11-16T00:00:00Z'}];activeId='sample';view={kind:'all',folder:null};query='';
  renderedNoteId=null;renderAll();mGo('note');
 }
 function selectLine(index=1,start=0,end=2){
  ed.focus();const line=ed.children[index];const walker=document.createTreeWalker(line,NodeFilter.SHOW_TEXT);const text=walker.nextNode();
  const r=document.createRange();r.setStart(text,start);r.setEnd(text,end);const s=getSelection();s.removeAllRanges();s.addRange(r);
  document.dispatchEvent(new Event('selectionchange'));
 }
 function press(command){
  const b=document.querySelector('[data-format="'+command+'"]');
  b.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,cancelable:true}));b.click();
 }
 reset();
 for(const [command,selector] of [['bold','b,strong'],['italic','i,em'],['underline','u'],['strikeThrough','s,strike']]){
  check(command+' selection, save and reload',()=>{
   reset();selectLine();press(command);
   assert(ed.querySelector(selector),'format missing');assert(getEditorText()==='示例标题\n格式测试正文\n末行','plain content changed');
   assert(activeNote().richContent.html.includes('<'),'style not saved');
   renderedNoteId=null;renderEditor();assert(ed.querySelector(selector),'format lost on reopen');
   selectLine();press(command);assert(!ed.querySelector(selector),'format did not toggle off');
  });
 }
 check('combined styles round trip',()=>{
  reset();selectLine();for(const command of ['bold','italic','underline','strikeThrough'])press(command);
  const text=getEditorText();renderedNoteId=null;renderEditor();assert(getEditorText()===text,'combined text changed');
  for(const tag of ['b','i','u','strike'])assert(ed.querySelector(tag)||tag==='strike'&&ed.querySelector('s'),'combined '+tag);
 });
 check('heading toggle and save',()=>{
  reset();selectLine();press('heading');assert(ed.querySelector('h2'),'heading missing');
  renderedNoteId=null;renderEditor();assert(ed.querySelector('h2'),'heading lost');
  selectLine();press('heading');assert(!ed.querySelector('h2'),'heading did not toggle off');
  assert(getEditorText()==='示例标题\n格式测试正文\n末行','heading changed plain text');
 });
 check('undo and redo formatting itself',()=>{
  reset();selectLine();press('bold');document.execCommand('undo');ed.dispatchEvent(new Event('input'));
  assert(!ed.querySelector('b,strong'),'format undo failed');document.execCommand('redo');ed.dispatchEvent(new Event('input'));
  assert(ed.querySelector('b,strong'),'format redo failed');
 });
 check('caret, undo and redo',()=>{
  reset();selectLine(1,2,2);press('bold');document.execCommand('insertText',false,'新增');ed.dispatchEvent(new Event('input'));
  assert(ed.querySelector('b,strong'),'caret typing not bold');
  document.execCommand('undo');ed.dispatchEvent(new Event('input'));assert(!getEditorText().includes('新增'),'undo failed');
  document.execCommand('redo');ed.dispatchEvent(new Event('input'));assert(getEditorText().includes('新增'),'redo failed');
 });
 check('new empty note accepts formatted typing',()=>{
  reset('');ed.focus();const r=document.createRange();r.selectNodeContents(ed);r.collapse(true);getSelection().removeAllRanges();getSelection().addRange(r);document.dispatchEvent(new Event('selectionchange'));
  press('bold');document.execCommand('insertText',false,'新文字');ed.dispatchEvent(new Event('input'));
  assert(getEditorText()==='新文字','empty note text changed');renderedNoteId=null;renderEditor();assert(ed.querySelector('b,strong'),'new note formatting lost');
 });
 check('cross line selection',()=>{
  reset();const r=document.createRange();r.setStart(ed.children[1].firstChild,1);r.setEnd(ed.children[2].firstChild,1);getSelection().removeAllRanges();getSelection().addRange(r);
  document.dispatchEvent(new Event('selectionchange'));press('underline');
  assert(getEditorText()==='示例标题\n格式测试正文\n末行','cross line text changed');
  renderedNoteId=null;renderEditor();assert(ed.querySelectorAll('u').length>=2,'cross line styles lost');
 });
 check('no selection leaks to another note',()=>{
  reset();selectLine();press('bold');notes.push({id:'other',content:'其他标题\n其他正文'});activeId='other';renderEditor();press('italic');
  assert(!ed.querySelector('b,i,em,strong'),'selection leaked');assert(getEditorText()==='其他标题\n其他正文','other text changed');
 });
 check('trash is read only',()=>{
  reset();notes[0].deleted=true;view={kind:'trash'};renderEditor();
  assert(ed.contentEditable==='false','trash editable');assert([...el('formatTools').querySelectorAll('button')].every(x=>x.disabled),'trash toolbar enabled');
 });
 check('empty selection has disabled controls',()=>{
  notes=[];activeId=null;renderEditor();assert([...el('formatTools').querySelectorAll('button')].every(x=>x.disabled),'empty toolbar enabled');
 });
 check('external plain update invalidates stale styles',()=>{
  reset();selectLine();press('bold');notes[0].content='外部更新\n保持新正文';renderEditor();
  assert(getEditorText()==='外部更新\n保持新正文','external update overwritten');assert(!ed.querySelector('b,strong'),'stale style reused');
 });
 check('safe rich HTML',()=>{
  const host=document.createElement('div');host.appendChild(cleanNoteHTML('<div onclick="alert(1)"><b>安全</b><script>bad()</scr'+'ipt><img src="https://example.invalid/x" onerror="bad()"><a href="javascript:bad()">链接</a><span style="font-style:italic;color:red;background-image:url(https://example.invalid/x)">字</span><svg onload="bad()"></svg></div>'));
  assert(!host.querySelector('script,img,svg,[onclick],[onerror],[style],a'),'unsafe content retained');assert(host.querySelector('b')&&host.querySelector('i'),'allowed styles lost');
 });
 check('styled blocks retain line boundaries',()=>{
  reset('第一行\n第二行');ed.replaceChildren(cleanNoteHTML('<div style="font-weight:bold">第一行</div><div style="font-style:italic;text-decoration:underline">第二行</div>'));
  assert(getEditorText()==='第一行\n第二行','cleaner merged lines');ed.dispatchEvent(new Event('input'));
  renderedNoteId=null;renderEditor();assert(ed.querySelector('b')&&ed.querySelector('i')&&ed.querySelector('u'),'block styles lost');
 });
 check('existing links images and blank lines round trip',()=>{
  const text='标题\n\n[文档](https://example.com/x)\n![w=120](tasknotes/assets/example.png)\n![截图说明](tasknotes/assets/caption.png)\n![](tasknotes/assets/empty.png)\n末行';reset(text);selectLine(0,0,1);press('underline');
  renderedNoteId=null;renderEditor();assert(getEditorText()===text,'legacy tokens changed');
  assert(ed.querySelector('a.note-link')&&ed.querySelector('img[data-rel]'),'attachments lost');
 });
 check('pasted HTML is plain text',()=>{
  reset();selectLine();const e=new Event('paste',{bubbles:true,cancelable:true});Object.defineProperty(e,'clipboardData',{value:{getData:t=>t==='text/plain'?'粘贴文字':'<img src=x onerror=bad()>'}});ed.dispatchEvent(e);
  assert(e.defaultPrevented,'paste was not intercepted');assert(getEditorText().includes('粘贴文字'),'plain paste missing');assert(!ed.querySelector('img'),'HTML paste retained');
 });
 check('format icons share optical height and rounded strokes',()=>{
  const icons=[...document.querySelectorAll('[data-format] svg')];assert(icons.length===7,'missing vector icons');
  const heights=[];
  const slimWidths={bold:16.65,heading:17.1,italic:16.2,underline:18.9,strikeThrough:20.7,insertUnorderedList:23.6,todo:22.5};
  for(const icon of icons){
   const r=icon.getBoundingClientRect(),g=icon.querySelector('g'),s=getComputedStyle(g),b=g.getBBox();
   assert(r.width===15&&r.height===15,'different display sizes');
   assert(s.strokeWidth==='2.25px'&&s.strokeLinecap==='round'&&s.strokeLinejoin==='round','inconsistent stroke');
   assert(!icon.querySelector('text'),'font dependency');heights.push(b.height);
   assert(Math.abs(b.width-slimWidths[icon.closest('button').dataset.format])<.02,'icon width not reduced by 10 percent');
   assert(b.x>=2&&b.y>=2&&b.x+b.width<=30&&b.y+b.height<=30,'drawing clipped');
  }
  assert(Math.max(...heights)-Math.min(...heights)<=.1,'different drawing heights');
 });
 check('italic stem stays inside serif bands',()=>{
  const paths=document.querySelectorAll('[data-format="italic"] path');assert(paths.length===2,'missing split strokes');
  const stem=paths[0],start=stem.getPointAtLength(0),end=stem.getPointAtLength(stem.getTotalLength()),radius=1.125;
  assert(getComputedStyle(stem).strokeLinecap==='butt','stem must have flat ends');
  assert(start.y>=3.5-radius&&start.y<=3.5+radius,'stem misses top bar');
  assert(end.y>=28.5-radius&&end.y<=28.5+radius,'stem misses bottom bar');
  const dy=end.y-start.y,dx=end.x-start.x,cornerY=radius*Math.abs(dx)/Math.hypot(dx,dy);
  assert(start.y-cornerY>3.5-radius&&end.y+cornerY<28.5+radius,'stem sticks beyond bar outline');
 });
 check('stacked navigation keeps current note reachable',()=>{
  reset();
  if(innerWidth<=820){
   assert(document.querySelector('.app').classList.contains('stack-layout'),'missing mobile stack');
   el('mBackList').click();assert(getComputedStyle(document.querySelector('.editor-pane')).display==='none','list did not hide editor');
   document.querySelector('.note-item[data-id="sample"]').click();
   assert(getComputedStyle(document.querySelector('.editor-pane')).display!=='none','selected note did not reopen');
   const bounds=ed.getBoundingClientRect();assert(bounds.width>innerWidth-2,'narrow editor width');
  } else {
   applyNotepadLayout('compact');assert(document.querySelector('.app').classList.contains('stack-layout'),'compact host not stacked');
   applyNotepadLayout('main');assert(!document.querySelector('.app').classList.contains('stack-layout'),'desktop layout not restored');
  }
 });
 check('search remains clearable after entering compact layout',()=>{
  reset();el('searchInput').value='不存在的筛选';el('searchInput').dispatchEvent(new Event('input'));
  assert(visibleNotes().length===0,'filter not applied');applyNotepadLayout('compact');mGo('list');
  const search=el('searchInput'),box=search.getBoundingClientRect();
  assert(box.width>40&&box.left>=0&&box.right<=innerWidth+1,'stack search unreachable');
  assert(search.value==='不存在的筛选','search draft lost');
  search.value='';search.dispatchEvent(new Event('input'));
  assert(query===''&&visibleNotes().length===1,'cannot clear compact filter');
  assert(document.querySelector('.note-item[data-id="sample"]'),'cleared list missing');
  applyNotepadLayout('main');reset();
 });
 check('bullet list keeps readable plain text',()=>{
  reset();selectLine();press('insertUnorderedList');
  assert(ed.querySelector('ul > li'),'list missing');
  assert(getEditorText()==='示例标题\n- 格式测试正文\n末行','list plain text '+JSON.stringify(getEditorText()));
  renderedNoteId=null;renderEditor();assert(ed.querySelector('ul > li'),'list lost on reopen');
  selectLine();press('insertUnorderedList');assert(!ed.querySelector('li'),'list did not toggle off');
  assert(getEditorText()==='示例标题\n格式测试正文\n末行','list toggle changed text');
 });
 check('plain dash lines load as a list without doubling',()=>{
  const text='标题\n- 第一项\n- \n正文';reset(text);
  assert(ed.querySelectorAll('ul > li').length===2,'dash lines not shown as list');assert(getEditorText()===text,'dash text changed '+JSON.stringify(getEditorText()));
  const li=ed.querySelector('li'),t=li.firstChild,r=document.createRange();r.setStart(t,0);r.setEnd(t,t.length);
  const s=getSelection();s.removeAllRanges();s.addRange(r);document.dispatchEvent(new Event('selectionchange'));
  press('insertUnorderedList');assert(!getEditorText().includes('- - '),'list prefix doubled');
  assert(getEditorText().startsWith('标题\n第一项'),'list off did not drop prefix '+JSON.stringify(getEditorText()));
 });
 check('dash space starts a list',()=>{
  reset('标题\n');ed.focus();const line=ed.children[1];line.textContent='-';
  const t=line.firstChild,r=document.createRange();r.setStart(t,1);r.collapse(true);const s=getSelection();s.removeAllRanges();s.addRange(r);
  const e=new KeyboardEvent('keydown',{key:' ',bubbles:true,cancelable:true});ed.dispatchEvent(e);
  assert(e.defaultPrevented&&ed.querySelector('ul > li'),'dash shortcut did not create list');
  assert(!getEditorText().includes('-\u00a0')&&!/\n-\s*-/.test(getEditorText()),'dash retained '+JSON.stringify(getEditorText()));
 });
 function selectLines(from,to){
  const pick=i=>{const all=[...ed.querySelectorAll(':scope > div, li')];return all[i]};
  const r=document.createRange();r.setStart(pick(from),0);r.selectNodeContents(pick(to));r.setStart(pick(from),0);
  const s=getSelection();s.removeAllRanges();s.addRange(r);document.dispatchEvent(new Event('selectionchange'));
 }
 function caret(node,offset){const r=document.createRange();r.setStart(node,offset);r.collapse(true);const s=getSelection();s.removeAllRanges();s.addRange(r);document.dispatchEvent(new Event('selectionchange'))}
 function clickBox(li){
  li.scrollIntoView({block:'center'});
  const b=li.getBoundingClientRect(),x=b.left-10,y=b.top+10,hit=document.elementFromPoint(x,y);
  assert(hit===li,'checkbox is not hittable: '+(hit&&hit.nodeName));
  const down=new MouseEvent('mousedown',{bubbles:true,cancelable:true,clientX:x,clientY:y});hit.dispatchEvent(down);
  assert(down.defaultPrevented,'checkbox press moved caret');
  hit.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:x,clientY:y}));
 }
 const same=(want,name)=>assert(getEditorText()===want,name+' '+JSON.stringify(getEditorText()));
 const reopen=()=>{renderedNoteId=null;renderEditor()};
 check('todo converts one line, checks, reopens and unchecks in place',()=>{
  reset();selectLine(1,3,3);press('todo');same('示例标题\n- [ ] 格式测试正文\n末行','convert');
  assert(getSelection().getRangeAt(0).collapsed&&getSelection().anchorOffset===3,'caret moved to '+getSelection().anchorOffset);
  assert(document.querySelector('[data-format=todo]').getAttribute('aria-pressed')==='true','todo not pressed');
  assert(document.querySelector('[data-format=insertUnorderedList]').getAttribute('aria-pressed')==='false','list pressed');
  clickBox(ed.querySelector('li'));same('示例标题\n- [x] 格式测试正文\n末行','check');
  assert(getComputedStyle(ed.querySelector('li')).textDecorationLine==='line-through','no line');
  reopen();assert(ed.querySelector('li').dataset.todo==='1','lost on reopen');
  delete notes[0].richContent;reopen();assert(ed.querySelector('li').dataset.todo==='1','lost from plain text');
  clickBox(ed.querySelector('li'));same('示例标题\n- [ ] 格式测试正文\n末行','uncheck');
  assert(getComputedStyle(ed.querySelector('li')).textDecorationLine==='none','line stayed');
  selectLine();
  const li=ed.querySelector('li');caret(li.firstChild,2);press('todo');same('示例标题\n格式测试正文\n末行','toggle off');
 });
 check('todo click on text only edits',()=>{
  reset('标题\n- [ ] 事项');const li=ed.querySelector('li'),b=li.getBoundingClientRect();
  li.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:b.left+8,clientY:b.top+8}));assert(li.dataset.todo==='0','text click checked');
 });
 check('todo converts existing dash text and struck lines',()=>{
  const text='工作\n\n未完成\n- 甲\n- 乙：[文档](https://example.com/x)\n\n已完成\n- 丙\n- 丁\n尾行';
  notes=[{id:'sample',content:text,updated:'2026-11-16T00:00:00Z',richContent:{version:1,text,html:'<div>工作</div><div><br></div><div>未完成</div><div>- 甲</div><div>- 乙：<a href="https://example.com/x">文档</a></div><div><br></div><div>已完成</div><div><s>- 丙</s></div><div><strike>- 丁</strike></div><div>尾行</div>'}}];
  activeId='sample';view={kind:'all'};reopen();assert(!ed.querySelector('li')&&ed.querySelector('s,strike'),'fixture not literal text');
  selectLines(3,4);press('todo');
  same('工作\n\n未完成\n- [ ] 甲\n- [ ] 乙：[文档](https://example.com/x)\n\n已完成\n- 丙\n- 丁\n尾行','open part');
  let all=[...ed.querySelectorAll(':scope > div, li')];const at=all.findIndex(x=>x.textContent.includes('丙'));
  selectLines(at,at+1);press('todo');
  same('工作\n\n未完成\n- [ ] 甲\n- [ ] 乙：[文档](https://example.com/x)\n\n已完成\n- [x] 丙\n- [x] 丁\n尾行','struck part');
  assert(!ed.querySelector('s,strike'),'strike kept');const saved=getEditorText();reopen();same(saved,'reopen');
  clickBox([...ed.querySelectorAll('li')].find(x=>x.textContent==='丙'));assert(getEditorText().includes('- [ ] 丙\n- [x] 丁'),'uncheck struck');
 });
 check('todo skips blank lines and an unselected next line',()=>{
  reset('标题\n甲\n\n乙\n丙');const r=document.createRange();r.setStart(ed.children[1].firstChild,0);r.setEnd(ed.children[4].firstChild,0);
  const s=getSelection();s.removeAllRanges();s.addRange(r);document.dispatchEvent(new Event('selectionchange'));
  press('todo');same('标题\n- [ ] 甲\n\n- [ ] 乙\n丙','blank');
 });
 check('todo keeps bold and partial strike',()=>{
  reset('标题\n甲乙丙丁');selectLine(1,0,2);press('bold');selectLine(1,0,1);press('strikeThrough');selectLines(1,1);press('todo');
  same('标题\n- [ ] 甲乙丙丁','partial');assert(ed.querySelector('li b,li strong')&&ed.querySelector('li s,li strike'),'inline style lost');
 });
 check('enter starts an unchecked todo and leaves on empty',()=>{
  reset('标题\n- [x] 甲\n末行');const t=ed.querySelector('li').firstChild;caret(t,1);document.execCommand('insertParagraph');
  document.execCommand('insertText',false,'乙');same('标题\n- [x] 甲\n- [ ] 乙\n末行','enter');
  document.execCommand('insertParagraph');same('标题\n- [x] 甲\n- [ ] 乙\n- [ ] \n末行','empty item');
  document.execCommand('insertParagraph');document.execCommand('insertText',false,'丙');same('标题\n- [x] 甲\n- [ ] 乙\n丙\n末行','leave');
 });
 check('enter at line start keeps the checked text',()=>{
  reset('标题\n- [x] 甲');caret(ed.querySelector('li').firstChild,0);document.execCommand('insertParagraph');same('标题\n- [ ] \n- [x] 甲','line start');
 });
 check('todo and plain list switch both ways',()=>{
  reset('标题\n- 甲\n- 乙');selectLines(1,2);press('todo');same('标题\n- [ ] 甲\n- [ ] 乙','to todo');
  selectLines(1,2);press('insertUnorderedList');same('标题\n- 甲\n- 乙','to list');
  selectLines(1,1);press('todo');same('标题\n- [ ] 甲\n- 乙','mixed');selectLines(1,2);press('todo');same('标题\n- [ ] 甲\n- [ ] 乙','fill');
  selectLines(1,2);press('todo');same('标题\n甲\n乙','both off');
 });
 check('todo shortcut in text and list',()=>{
  for(const [mark,list] of [['[]',0],['[ ]',0],['【】',0],['[]',1]]){
   reset(list?'标题\n- 占位':'标题\n占位');const line=ed.children[1].querySelector('li')||ed.children[1];line.textContent=mark;caret(line.firstChild,mark.length);
   const e=new KeyboardEvent('keydown',{key:' ',bubbles:true,cancelable:true});ed.dispatchEvent(e);
   assert(e.defaultPrevented,'not handled '+mark);document.execCommand('insertText',false,'甲');same('标题\n- [ ] 甲','shortcut '+mark);
  }
 });
 check('todo in an empty note and on an empty line',()=>{
  reset('');ed.focus();caret(ed,0);press('todo');document.execCommand('insertText',false,'甲');same('- [ ] 甲','empty note');
  reset('标题\n');caret(ed.children[1],0);press('todo');document.execCommand('insertText',false,'乙');same('标题\n- [ ] 乙','empty line');
 });
 const undo=(shiftKey=false)=>{const e=new KeyboardEvent('keydown',{key:'z',metaKey:true,shiftKey,bubbles:true,cancelable:true});ed.dispatchEvent(e);if(!e.defaultPrevented){document.execCommand(shiftKey?'redo':'undo');ed.dispatchEvent(new Event('input'))}return e.defaultPrevented};
 check('todo batch undo, redo and earlier typing',()=>{
  reset('标题\n甲\n乙');caret(ed.children[1].firstChild,1);document.execCommand('insertText',false,'一');
  selectLines(1,2);press('todo');clickBox(ed.querySelector('li'));same('标题\n- [x] 甲一\n- [ ] 乙','start');
  assert(undo(),'check not undone');same('标题\n- [ ] 甲一\n- [ ] 乙','undo check');
  assert(undo(),'batch not undone');same('标题\n甲一\n乙','undo batch');
  assert(undo(true),'batch not redone');same('标题\n- [ ] 甲一\n- [ ] 乙','redo batch');
  assert(undo(true),'check not redone');same('标题\n- [x] 甲一\n- [ ] 乙','redo check');
  undo();undo();assert(!undo(),'typing should use native undo');same('标题\n甲\n乙','undo typing');
 });
 check('typing after a todo is undone before the todo',()=>{
  reset('标题\n甲');selectLines(1,1);press('todo');caret(ed.querySelector('li').firstChild,1);document.execCommand('insertText',false,'乙');same('标题\n- [ ] 甲乙','typed');
  undo();same('标题\n- [ ] 甲','typing first');undo();same('标题\n甲','then todo');
 });
 check('list button keeps links and images whole and can be undone',()=>{
  const lines=['[文档](https://example.com/x)','[文档](https://example.com/z)后','前[文档](https://example.com/y)后','图![w=50](tasknotes/assets/a.png)'],text='标题\n'+lines.join('\n')+'\n尾';
  for(let i=1;i<=lines.length;i++){
   reset(text);selectLines(i,i);press('insertUnorderedList');const want=text.split('\n');want[i]='- '+want[i];same(want.join('\n'),'one line '+i);
   assert(undo(),'not undone '+i);same(text,'undo '+i);
  }
  reset(text);selectLines(1,4);press('insertUnorderedList');const on='标题\n- '+lines.join('\n- ')+'\n尾';same(on,'batch');
  reopen();same(on,'reopen');selectLines(1,4);press('insertUnorderedList');same(text,'off');assert(undo(),'off not undone');same(on,'undo off');
 });
 check('list button strips typed dashes, skips blanks and splits a list',()=>{
  reset('标题\n甲\n\n乙');ed.children[1].firstChild.data='- 甲';selectLines(1,3);press('insertUnorderedList');same('标题\n- 甲\n\n- 乙','dash and blank');
  reset('标题\n- 甲\n- 乙\n- 丙');caret(ed.querySelectorAll('li')[1].firstChild,1);press('insertUnorderedList');same('标题\n- 甲\n乙\n- 丙','middle off');
  assert(getSelection().anchorNode.textContent==='乙'&&getSelection().anchorOffset===1,'caret lost');press('insertUnorderedList');same('标题\n- 甲\n- 乙\n- 丙','middle on');
  assert(ed.querySelectorAll('ul').length===1,'lists not joined');
  ed.querySelector('li').appendChild(document.createElement('br'));caret(ed.querySelector('li').firstChild,0);press('insertUnorderedList');same('标题\n甲\n- 乙\n- 丙','placeholder became a line break');
 });
 check('dash shortcut before a link keeps it',()=>{
  reset('标题\n[文档](https://example.com/x)');const line=ed.children[1];line.prepend('-');caret(line.firstChild,1);
  ed.dispatchEvent(new KeyboardEvent('keydown',{key:' ',bubbles:true,cancelable:true}));same('标题\n- [文档](https://example.com/x)','link lost');
  assert(undo(),'shortcut not undone');same('标题\n-[文档](https://example.com/x)','undo shortcut');
 });
 check('list in an empty note accepts typing',()=>{
  reset('');ed.focus();caret(ed,0);press('insertUnorderedList');document.execCommand('insertText',false,'甲');same('- 甲','empty note');
 });
 check('todo keeps links and images whole',()=>{
  const body='[文档](https://example.com/x)\n前[文档](https://example.com/y)后\n图![w=50](tasknotes/assets/a.png)';
  reset('标题\n'+body+'\n尾');selectLines(1,3);press('todo');same('标题\n- [ ] '+body.replaceAll('\n','\n- [ ] ')+'\n尾','on');
  selectLines(1,3);press('todo');same('标题\n'+body+'\n尾','off');
 });
 check('todo works on lines left loose by the list button',()=>{
  reset('标题\n尾');ed.children[0].after('甲',document.createElement('br'),'乙',document.createElement('br'));
  caret(ed.children[0].nextSibling,0);
  press('todo');assert(getEditorText().startsWith('标题\n- [ ] 甲\n乙'),'loose '+JSON.stringify(getEditorText()));
 });
 check('todo is read only in trash and hidden from list titles',()=>{
  reset('- [x] 甲\n- [ ] 乙');assert(titleOf(notes[0])==='甲'&&previewOf(notes[0])==='乙','marker in list title');
  notes[0].deleted=true;view={kind:'trash'};renderEditor();const li=ed.querySelector('li'),b=li.getBoundingClientRect();
  li.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:b.left-10,clientY:b.top+8}));assert(li.dataset.todo==='1','trash changed');
 });
 check('todo attribute is sanitized',()=>{
  const host=document.createElement('div');host.appendChild(cleanNoteHTML('<ul><li data-todo="1" data-x="1">甲</li><li data-todo="bad">乙</li></ul><div data-todo="1">丙</div>'));
  assert(host.innerHTML==='<ul><li data-todo="1">甲</li><li>乙</li></ul><div>丙</div>',host.innerHTML);
 });
 check('mobile toolbar is reachable',()=>{
  reset();for(const b of document.querySelectorAll('[data-format], #btnDelete')){
   const r=b.getBoundingClientRect();assert(r.width>=30&&r.height>=26,'small button');assert(r.left>=0&&r.right<=innerWidth+1,'button outside viewport');
  }
 });
 selectLine();press('bold');
 const originalFetch=window.fetch;let deliver;
 window.fetch=()=>new Promise(resolve=>{deliver=()=>resolve({json:async()=>({notes:[{id:'sample',content:'过期响应'}],activeId:'sample'})})});
 const pendingRead=load();selectLine();press('underline');deliver();await pendingRead;window.fetch=originalFetch;
 check('late read cannot erase formatting',()=>{assert(activeNote().content!=='过期响应'&&activeNote().richContent,'stale read erased edits')});
 // 原生窗口外的iframe计时器可能降频，按实际POST等待而不是固定睡眠。
 const expectedHTML=activeNote().richContent && activeNote().richContent.html;
 for(let i=0;i<40&&!savedWrites.some(w=>w.notes.some(n=>n.richContent&&n.richContent.html===expectedHTML));i++)await new Promise(r=>setTimeout(r,100));
 check('saved API payload contains text and style',()=>{assert(savedWrites.length>0,'no API save');assert(savedWrites.some(w=>w.notes.some(n=>n.richContent&&n.richContent.text===n.content)),'style not in payload '+JSON.stringify({writes:savedWrites,current:activeNote()}))});
 await load();renderedNoteId=null;renderEditor();
 check('saved POST reloads through GET with styles',()=>{assert(ed.querySelector('b,strong')&&ed.querySelector('u'),'saved styles lost after GET')});
 parent.postMessage({width:innerWidth,passed,errors},'*');
});
'''


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('swiftc'), reason='Requires native WebKit')
def test_native_webkit_formatting_round_trip_and_mobile(tmp_path):
    page = SOURCE.replace('<script>', MOCK + '<script>', 1).replace('</body>', '<script>'+CHECKS+'</script></body>')
    encoded = json.dumps(page).replace('</', '<\\/')
    outer = '''<!doctype html><script>
const source=SOURCE;const results=[];
const widths=[320,390,1280];let current;
function next(){if(!widths.length){window.webkit.messageHandlers.result.postMessage(results);return}
 current=document.createElement('iframe');current.style.width=widths.shift()+'px';current.style.height='850px';current.srcdoc=source;document.body.appendChild(current)}
window.addEventListener('message',e=>{if(e.source!==current.contentWindow)return;results.push(e.data);current.remove();next()});window.onload=next;
</script>'''.replace('SOURCE', encoded)
    html = tmp_path / 'formatting.html'; html.write_text(outer, encoding='utf-8')
    binary = tmp_path / 'webkit'
    subprocess.run(['swiftc', str(ROOT/'caroline/tests/fixtures/chat_latency_webkit.swift'), '-o', str(binary)], check=True, capture_output=True, text=True, timeout=90)
    result = subprocess.run([str(binary), str(html)], capture_output=True, text=True, timeout=50)
    assert result.returncode == 0, result.stderr
    cases = json.loads(result.stdout)
    assert len(cases) == 3
    for case in cases:
        assert not case['errors'], case
        assert len(case['passed']) >= 48
