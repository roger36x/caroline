"""信息侧栏：复用素材、类型映射、截断与清空字号的隔离 WebKit 回归。"""
import json
import os
from pathlib import Path
import re
import shutil
import sys

import pytest
from frontend_context_webkit import webkit, function  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.desktop, pytest.mark.skipif(
    sys.platform != 'darwin' or not shutil.which('swiftc') or os.environ.get('DESK_WEBKIT_TESTS') != '1',
    reason='需显式启用原生 WebKit 验证')]


@pytest.mark.parametrize('theme,width', [('dark',1200), ('light',1200), ('dark',900), ('light',900)])
def test_sidebar_icons_keep_names_and_metadata_readable(webkit, theme, width):
    source = (ROOT / 'frontend/app-chat-situation.js').read_text()
    core = (ROOT / 'frontend/app-core.js').read_text()
    keys = ('folder', 'note', 'image', 'code', 'browser', 'braces', 'link', 'file')
    icons = {key: json.loads(re.search(r'^  ' + key + r': (".*"),$', core, re.M).group(1)) for key in keys}
    folder = re.search(r'^const HS_SIT_FOLDER_ICON = .*;$', source, re.M).group(0)
    production = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationPaint',
        'hsSituationArtifactIcon', 'hsSituationArtifactCleanTitle',
        'hsSituationArtifactClusters', 'hsSituationPaintArtifacts'))
    approval = '\n'.join(function('app-approval.js', name) for name in ('_apprSectionState', '_apprPlaceSection'))
    script = ('const ICONS=' + json.dumps(icons) + ';\n' + folder + '\n' + production + '\n' + approval + r'''
const HS_SIT_PROJECT_LIMIT=3,HS_SIT_ARTIFACT_LIMIT=4;
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return false;}
function hsEsc(s){const el=document.createElement('span');el.textContent=String(s);return el.innerHTML;}
function hsSituationSyncArtifacts(){} function hsSituationSyncMemory(){} function hsSituationPaintChanges(){}
function hsSituationTruncatedTitle(){} function hsSituationTipBind(){} function hsSituationAgo(){return 'Just now';}
let openedProject=null,openedArtifact=null;
function hsSituationOpenProject(p){openedProject=p;}
function hsSituationOpenArtifact(v,p){openedArtifact=p;}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 const page=document.querySelector('.hs-page');page.innerHTML=hsSituationMarkup();
 const projects=Array.from({length:4},(_,i)=>({name:'project-'+i+'-long'.repeat(20),branch:'branch/'+'long'.repeat(20)}));
 const kinds=['image','doc','demo','page','data','doc','dir','unknown','demo'];
 const v={el:page,artifacts:kinds.map((kind,i)=>({kind,ref:'file-'+i,title:'Artifact <img src=x> '+'long'.repeat(20),external:i===5,entry:i===8?'demo/index.html':''}))};
 const q=s=>page.querySelector(s), sidebar=q('.hs-sit'), records=q('.hs-sit-records');
 const approval=q('.hs-sit-approvals'), recap=q('.hs-sit-recap');
 const visible=e=>e.getBoundingClientRect().height>0;
 assert(sidebar.firstElementChild===q('.hs-sit-artifacts')&&approval.parentElement===records,'artifacts are first, history is in records');
 hsSituationPaint(v,{domain:'fixture',projects,recap:{text:'Synthetic recap',updated:1}});
 assert(visible(recap)&&recap.textContent.includes('Synthetic recap'),'recap with content is visible');
 hsSituationPaint(v,{domain:'fixture',projects});hsSituationPaintArtifacts(v);
 assert(!visible(recap),'empty recap does not take space');
 approval.hidden=false;
 _apprSectionState(approval,true); _apprPlaceSection(approval,true);
 assert(sidebar.firstElementChild===approval&&!approval.classList.contains('collapsed'),'pending approvals appear first and expand');
 _apprSectionState(approval,false); _apprPlaceSection(approval,false);
 assert(approval.parentElement===records&&approval.classList.contains('collapsed'),'history moves back and folds');
 page.querySelector('.hs-sit-projects').classList.add('open');
 page.querySelector('.hs-sit-artifacts').classList.add('open');
 page.querySelector('.hs-sit-approval-clear').hidden=false;
 assert(!page.querySelector('.hs-sit-icon img'),'no colored bitmap icons');
 assert(!page.querySelector('.hs-sit-artifact-kind'),'no redundant kind labels');
 for(const row of page.querySelectorAll('.hs-sit-artifact')){
  assert(row.children.length===2,'artifact only contains icon and name');
 }
 for(const icon of page.querySelectorAll('.hs-sit-icon')){
  const folder=icon.querySelector('.ico-folder-open'),svg=icon.querySelector('svg');
  if(folder){
   const style=getComputedStyle(folder);
   assert(style.backgroundColor===style.color&&style.webkitMaskImage!=='none','menu folder uses monochrome mask');
   assert(folder.getBoundingClientRect().width===12&&folder.getBoundingClientRect().height===12,'cropped folder optically matches padded SVG');
   continue;
  }
  assert(svg&&svg.getAttribute('stroke')==='currentColor','monochrome icon inherits color');
  for(const node of [svg,...svg.querySelectorAll('*')]){
   for(const attr of ['stroke','fill']){
    const value=node.getAttribute(attr);
    assert(value===null||value==='none'||value==='currentColor','no fixed color');
   }
  }
 }
 for(const icon of page.querySelectorAll('.hs-sit-project .hs-sit-icon')){
  assert(icon.querySelector('.ico-folder-open'),'reuse exact project-menu folder');
 }
 await new Promise(requestAnimationFrame);
 const clear=page.querySelector('.hs-sit-approval-clear'),heading=page.querySelector('h2');
 assert(parseFloat(getComputedStyle(clear).fontSize)===11.5,'clear reduced to 11.5px');
 assert(parseFloat(getComputedStyle(clear).fontSize)<parseFloat(getComputedStyle(heading).fontSize),'clear secondary to title');
 const expected=['image','note','code','browser','braces','link','folder','file','folder'];
 for(const [i,row] of [...page.querySelectorAll('.hs-sit-artifact')].entries()){
  const icon=row.querySelector('.hs-sit-icon'),name=row.querySelector('.hs-sit-artifact-name');
  if(expected[i]==='folder')assert(icon.querySelector('.ico-folder-open'),'directory uses project-menu folder');
  else assert(icon.querySelector('svg').dataset.deskIcon==='ICONS.'+expected[i],'monochrome type icon '+i);
  assert(icon.getAttribute('aria-hidden')==='true','decoration not read twice');
  assert(!name.querySelector('img'),'title remains escaped');
 }
 for(const row of page.querySelectorAll('.hs-sit-project,.hs-sit-artifact')){
  const icon=row.querySelector('.hs-sit-icon'),name=row.querySelector('.hs-sit-project-name,.hs-sit-artifact-name');
  const r=row.getBoundingClientRect(),ir=icon.getBoundingClientRect(),nr=name.getBoundingClientRect();
  assert(ir.width===14&&ir.height===14,'fixed icon slot');
  const artwork=icon.firstElementChild.getBoundingClientRect();
  assert(Math.abs((artwork.left+artwork.right)-(ir.left+ir.right))<1,'artwork centered horizontally');
  assert(Math.abs((artwork.top+artwork.bottom)-(ir.top+ir.bottom))<1,'artwork centered vertically');
  assert(nr.left>=ir.right+6&&nr.width>50,'name has readable width after icon');
  assert(getComputedStyle(name).textOverflow==='ellipsis'&&(name.scrollWidth>name.clientWidth||name.scrollHeight>name.clientHeight),'long name truncates');
  assert(row.scrollWidth<=row.clientWidth+1,'metadata does not overflow row');
  const meta=row.querySelector('.hs-sit-branch');
  if(meta)assert(meta.getBoundingClientRect().left>=nr.right-1&&meta.getBoundingClientRect().right<=r.right+1,'metadata remains separate');
 }
 page.querySelector('.hs-sit-project').click();page.querySelector('.hs-sit-artifact').click();
 assert(openedProject===projects[0]&&openedArtifact===v.artifacts[0],'row actions preserved');
}
''')
    webkit('<main class="hs-page overlay-content hs-sit-open" style="width:100%;height:844px"></main>',
           script, width, 844, theme)


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_artifact_series_groups_and_filter_in_webkit(webkit, theme):
    source = (ROOT / 'frontend/app-chat-situation.js').read_text()
    core = (ROOT / 'frontend/app-core.js').read_text()
    keys = ('folder', 'note', 'image', 'code', 'browser', 'braces', 'link', 'file')
    icons = {key: json.loads(re.search(r'^  ' + key + r': (".*"),$', core, re.M).group(1)) for key in keys}
    folder = re.search(r'^const HS_SIT_FOLDER_ICON = .*;$', source, re.M).group(0)
    production = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationArtifactIcon',
        'hsSituationArtifactCleanTitle', 'hsSituationArtifactClusters',
        'hsSituationPaintArtifacts'))
    script = ('const ICONS=' + json.dumps(icons) + ';\n' + folder + '\n' + production + r'''
const HS_SIT_ARTIFACT_LIMIT=4;
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return true;}
function hsEsc(s){const el=document.createElement('span');el.textContent=String(s);return el.innerHTML;}
function hsSituationTipBind(){}
let opened=null;
function hsSituationOpenArtifact(_v,item){opened=item;}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 const page=document.querySelector('.hs-page');page.innerHTML=hsSituationMarkup();
 const now=Date.now();
 const items=[
  {ref:'跨机房流量切换方案与投入评估-20261217.md',title:'跨机房流量切换方案与投入评估-20261217',kind:'doc',at:now},
  {ref:'2026年Q4-目标总结与里程碑详情-20261217.md',title:'2026年Q4-目标总结与里程碑详情-20261217',kind:'doc',at:now-1000},
  {ref:'2026年Q4-目标预评分-20261217.md',title:'2026年Q4-目标预评分-20261217',kind:'doc',at:now-2000},
  {ref:'2026年Q4核心进展-汇报稿-20261217.md',title:'2026年Q4核心进展-汇报稿-20261217',kind:'doc',at:now-3000},
  {ref:'网关告警运营日报-20261216.html',title:'网关告警运营日报-20261216',kind:'page',at:now-90000000},
  {ref:'网关告警规则清单-20261216.json',title:'网关告警规则清单-20261216',kind:'data',at:now-91000000},
 ];
 const v={el:page,situation:{domain:'wf'},artifacts:items};
 hsSituationPaintArtifacts(v);
 const search=page.querySelector('.hs-sit-artifact-search');
 assert(!search.hidden&&search.getBoundingClientRect().height>=26,'search visible when >4 items');
 const groups=[...page.querySelectorAll('.hs-sit-artifact-group')];
 assert(groups.length===2,'two B2 series folder headers created');
 assert(groups[0].querySelector('.hs-sit-artifact-group-name').textContent==='2026年Q4','series header clean title');
 assert(groups[0].querySelector('.hs-sit-artifact-group-pill').textContent.includes('3'),'series count pill');
 const childrenBox=groups[0].parentElement.querySelector('.hs-sit-artifact-children');
 assert(getComputedStyle(childrenBox).display==='none','series children collapsed initially');
 groups[0].click();
 assert(getComputedStyle(childrenBox).display==='flex'&&groups[0].getAttribute('aria-expanded')==='true','clicking group expands children');
 const childRows=[...childrenBox.querySelectorAll('.hs-sit-artifact')];
 assert(childRows.length===3&&childRows[0].getBoundingClientRect().width>150,'expanded child rows readable');
 childRows[1].click();
 assert(opened===items[2],'clicking child opens exact artifact');
 v.artifactQuery='规则清单';
 hsSituationPaintArtifacts(v);
 const filtered=[...page.querySelectorAll('.hs-sit-artifact')];
 assert(filtered.length===1&&filtered[0].textContent.includes('网关告警规则清单'),'query flattens and matches target');
}
''')
    webkit('<main class="hs-page overlay-content hs-sit-open" style="width:100%;height:844px"></main>',
           script, 1200, 844, theme)
