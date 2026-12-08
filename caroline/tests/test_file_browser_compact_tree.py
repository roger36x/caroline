"""纯文件查看器：所有宽度无目录树，仅请求当前文件，保留阅读与应用出口。"""
import json
import os
from pathlib import Path
import re
import shutil
import sys

import pytest
from frontend_context_webkit import webkit  # noqa: F401

FRONT = Path(__file__).resolve().parents[2] / 'frontend'
PAGE = (FRONT / 'pages/file-browser.html').read_text()
pytestmark = pytest.mark.skipif(
    sys.platform != 'darwin' or not shutil.which('swiftc') or os.environ.get('DESK_WEBKIT_TESTS') != '1',
    reason='需显式启用原生 WebKit 验证')


@pytest.mark.parametrize('width', [390, 900, 1280])
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_viewer_without_tree_preserves_previews_and_navigation(webkit, width, theme):
    css = re.search(r'<style>(.*?)</style>', PAGE, re.S).group(1)
    body = re.search(r'<body>(.*?)<script>', PAGE, re.S).group(1)
    production = re.search(r'<script>(.*?)</script>', PAGE, re.S).group(1)
    script = r'''
const errors=[],requests=[],remembered=[],opened=[];
window.addEventListener('error',e=>errors.push(e.message));
window.fileBrowserRemember=(...args)=>remembered.push(args);
window.fileOpenCandidates=()=>[{key:'ide',label:'IDE',handler:'ide'}];
window.openFileInApp=(...args)=>opened.push(args);
history.replaceState=()=>{};
const files={'guide.md':'# Guide\n\n[Next](next.txt)\n\n**中文**后续',
 'next.txt':'first\nsecond\nthird','old.txt':'old result','new.txt':'new result'};
window.fetch=async url=>{
 const u=new URL(url,'http://fixture.test');requests.push(u);
 const path=u.searchParams.get('path');
 if(path==='old.txt')await new Promise(r=>setTimeout(r,70));
 if(path==='missing.txt')return {ok:false,status:404};
 return {ok:true,status:200,headers:{get:()=> 'text/plain'},text:async()=>files[path]||''};
};
''' + (FRONT / 'vendor/markdown-it.min.js').read_text() + '\n' + production + r'''
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function pause(ms=20){await new Promise(r=>setTimeout(r,ms));}
function open(path,line='',dir=false,root='fixture'){
 dispatchEvent(new MessageEvent('message',{source:window,origin:location.origin,
  data:{type:'file-browser-open',root,path,line,dir}}));
}
async function run(){
 await pause();
 assert(errors.length===0,'no startup error: '+errors);
 assert(!document.querySelector('#side,#tree,#side-toggle,#side-divider,#mask'),'no directory UI');
 assert(requests.length===0,'empty viewer does not scan directories');
 assert(document.querySelector('#content').textContent.includes('从会话或制品'),'empty guidance');
 const main=document.querySelector('#main').getBoundingClientRect();
 assert(main.left===0&&Math.abs(main.width-innerWidth)<1,'viewer uses all available width');
 open('guide.md');await pause();
 assert(document.querySelector('.doc h1').textContent==='Guide','markdown preview');
 assert(document.querySelector('.doc strong').textContent==='中文','markdown emphasis preserved');
 document.querySelector('.doc a').click();await pause();
 assert(document.querySelectorAll('.line').length===3,'relative link opens text');
 assert(remembered.at(-1)[1]==='next.txt','relative navigation remembered');
 open('next.txt','2');await pause();
 assert(document.querySelector('.line.on .ln').textContent==='2','line target preserved');
 document.querySelector('#open-app').click();
 assert(opened.at(-1)[2]==='next.txt','IDE exit preserved');
 document.querySelector('#open-app-menu').click();
 assert(document.querySelector('[data-action="save-as"]'),'save-as action preserved');
 open('image.png');await pause();
 assert(document.querySelector('.media img').getAttribute('src').includes('raw=1'),'image preview');
 open('demo.html');await pause();
 assert(document.querySelector('iframe.web').sandbox.contains('allow-scripts'),'HTML preview sandbox');
 open('docs','',true);await pause();
 assert(document.querySelector('#content').textContent.includes('当前为目录'),'directory explicitly not previewable');
 assert(document.querySelector('#open-with').hidden,'no file actions on directory');
 open('missing.txt');await pause();
 assert(document.querySelector('#content').textContent.includes('无法预览'),'failure visible');
 open('old.txt');open('new.txt','','','other-root');await pause(100);
 assert(document.querySelector('.lc').textContent==='new result','late old request cannot overwrite');
 assert(requests.every(u=>u.pathname==='/workbench/fs'&&u.searchParams.get('file')==='1'),'all filesystem requests target files, never directories');
 assert(requests.at(-1).searchParams.get('root')==='other-root','root switch targets latest file');
 for(const mode of ['compact','main','compact']){
  document.documentElement.dataset.layout=mode;
  dispatchEvent(new MessageEvent('message',{source:window,origin:location.origin,data:{type:'caroline-layout',mode}}));
 }
 assert(!document.querySelector('#side,#tree,#side-toggle'),'layout changes cannot restore tree');
 assert(errors.length===0,'no runtime errors: '+errors);
}
'''
    webkit('<style>' + css + '</style>' + body, script, width, 844, theme)
