"""侧栏记忆仅显示项目概况，完整阅读仍显示全文；不读取真实记忆。"""
import os
from pathlib import Path
import re
import shutil
import sys

import pytest
from frontend_context_webkit import webkit, function  # noqa: F401

FRONT = Path(__file__).resolve().parents[2] / 'frontend'
pytestmark = pytest.mark.skipif(
    sys.platform != 'darwin' or not shutil.which('swiftc') or os.environ.get('DESK_WEBKIT_TESTS') != '1',
    reason='需显式启用原生 WebKit 验证')


@pytest.mark.parametrize('theme,width', [('dark',1200), ('light',1200), ('dark',900), ('light',900)])
def test_memory_body_scope_cache_failure_and_stale_response(webkit, theme, width):
    source = (FRONT / 'app-settings-memory.js').read_text()
    strip = re.search(r'^function _stripFm[^\n]+', source, re.M).group(0)
    production = '\n'.join(function('app-chat-situation.js', name) for name in (
        'hsSituationMarkup', 'hsSituationVisible', 'hsSituationSyncMemory'))
    script = (FRONT / 'vendor/markdown-it.min.js').read_text() + '\n' + strip + '\n' + production + '\n' + function('app-settings-memory.js', 'projectMemoryBodyHtml') + r'''
const md=window.markdownit({html:false}),calls=[],readers=[];
const text='---\nid: fixture\n---\n## Project context\n\nSynthetic current project.\n\n'+
 ('Long synthetic overview with `path/segment` and **bold**.\n\n'.repeat(35))+
 '<img src=x onerror=alert(1)>\n\n```text\n'+('long-code-'.repeat(100))+'\n```\n\n'+
 '## Decisions & rejections\n\nDecision must stay out of sidebar.\n\n'+
 '## Constraints & principles\n\nConstraint must stay out of sidebar.\n\n'+
 '## Open questions\n\nQuestion must stay out of sidebar.';
function hsSituationArtifactsFolded(){return false;}
function hsSituationMemoryFolded(){return false;}
function openWorkflowMemory(p){readers.push(p);}
let fail=false;
async function api(url,opts){
 calls.push(url);
 if(fail)throw Error('synthetic failure');
 if(url.includes('domain=slow'))await new Promise(r=>setTimeout(r,65));
 if(url.includes('domain=empty'))return {items:[]};
 if(url.startsWith('/workbench/project-memory'))return {items:[{path:'model-'+new URL(url,'http://fixture.test').searchParams.get('domain')+'.md'}]};
 if(url.includes('model-nooverview.md'))return '## Decisions & rejections\n\nNo overview in this model.';
 if(url.startsWith('/workbench/memory?'))return text;
 throw Error('unexpected API '+url);
}
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 const sample='Preamble excluded.\n\n## Project context\n\nOverview kept.\n\n### Detail\n\nNested kept.\n\n## Decisions & rejections\n\nDecision excluded.';
 for(const locale of ['zh','en']){
  DeskI18n.setLocale(locale);
  const overview=projectMemoryBodyHtml(sample,true);
  assert(overview.includes('Overview kept.')&&overview.includes('Nested kept.'),'keep section and nested heading '+locale);
  assert(!overview.includes('Preamble excluded.')&&!overview.includes('Decision excluded.'),'exclude other sections '+locale);
  assert(projectMemoryBodyHtml(sample).includes('Decision excluded.'),'full reader retains all sections '+locale);
  assert(projectMemoryBodyHtml('## 项目概况\n\nChinese overview.\n\n## 其他\n\nOther.',true).includes('Chinese overview.'),'Chinese stored heading '+locale);
  assert(!projectMemoryBodyHtml('## Other\n\nNot overview.',true),'missing overview never falls back to full text');
  assert(!projectMemoryBodyHtml('## Project context\n\n## Other\n\nNot overview.',true),'empty overview explicit');
  assert(!projectMemoryBodyHtml('## Project context\n\nOverview.\n\n# New document\n\nExcluded.',true).includes('Excluded.'),'h1 ends overview');
 }
 DeskI18n.setLocale('zh');
 const page=document.querySelector('.hs-page');page.innerHTML=hsSituationMarkup();
 const v={el:page,situation:{domain:'fixture:branch'}},host=page.querySelector('.hs-sit-memory-body');
 const open=page.querySelector('.hs-sit-memory-open');
 await hsSituationSyncMemory(v);
 assert(calls.length===0,'closed sidebar never reads memory');
 page.classList.add('hs-sit-open');await hsSituationSyncMemory(v);
 assert(calls[0].endsWith('domain=fixture'),'workspace model, not session or branch');
 assert(host.querySelector('h2').textContent==='项目概况','reuse localized project model renderer');
 assert(host.textContent.includes('Synthetic current project.')&&!host.textContent.includes('id: fixture'),'body without frontmatter');
 assert(!host.textContent.includes('must stay out')&&!host.textContent.includes('已定方案'),'sidebar contains overview only');
 assert(!host.querySelector('img,script'),'markdown HTML stays inert');
 const sidebar=page.querySelector('.hs-sit');
 assert(getComputedStyle(host).overflowY==='visible'&&host.scrollHeight<=host.clientHeight+1,'memory has no nested vertical scroller');
 assert(sidebar.scrollHeight>sidebar.clientHeight,'long memory uses sidebar scroll');
 sidebar.scrollTop=sidebar.scrollHeight;
 assert(sidebar.scrollTop>0,'sidebar can reach end of memory');
 const last=host.lastElementChild.getBoundingClientRect(),bounds=sidebar.getBoundingClientRect();
 assert(last.bottom<=bounds.bottom+1&&last.bottom>bounds.top,'last memory block reachable');
 assert([...sidebar.querySelectorAll('*')].every(node=>!['auto','scroll'].includes(getComputedStyle(node).overflowY)||node.scrollHeight<=node.clientHeight+1),'no nested vertical scrollable area');
 sidebar.scrollTop=0;
 assert(host.scrollWidth<=host.clientWidth+1,'long code does not widen sidebar');
 const title=host.querySelector('h2').getBoundingClientRect(),outer=host.getBoundingClientRect();
 assert(title.left>=outer.left-1&&title.right<=outer.right+1,'headings fit narrow panel');
 assert(!page.querySelector('[contenteditable],textarea'),'read-only');
 const n=calls.length;await hsSituationSyncMemory(v);assert(calls.length===n,'minute cache prevents repeated reads');
 open.click();assert(readers[0].id==='fixture','full reader keeps workspace scope');
 v.situation.domain='empty';await hsSituationSyncMemory(v);
 assert(host.textContent.includes('尚无项目记忆')&&open.hidden,'empty model explicit, no stale body');
 v.situation.domain='nooverview';await hsSituationSyncMemory(v);
 assert(host.textContent.includes('暂无项目概况')&&!open.hidden,'missing overview explicit, full reader still available');
 assert(!host.textContent.includes('No overview in this model.'),'missing overview never displays another section');
 v.situation.domain='broken';fail=true;await hsSituationSyncMemory(v);
 assert(host.querySelector('.hs-sit-memory-retry'),'error visible with retry');
 fail=false;host.querySelector('button').click();await new Promise(r=>setTimeout(r,10));
 assert(host.textContent.includes('Synthetic current project.'),'retry restores body');
 v.situation.domain='slow';const slow=hsSituationSyncMemory(v);
 v.situation.domain='latest';await hsSituationSyncMemory(v);await slow;
 assert(calls.at(-1).includes('model-latest.md'),'late old model metadata cannot read wrong body');
 assert(v.situationMemoryDomain==='latest'&&!v.situationMemoryBusy,'latest state settled');
 assert(calls.every(url=>url.startsWith('/workbench/project-memory?')||url.startsWith('/workbench/memory?')),'only existing read endpoints');
 page.classList.remove('hs-sit-open');const before=calls.length;
 await hsSituationSyncMemory(v,true);assert(calls.length===before,'forced refresh also respects closed sidebar');
}
'''
    webkit('<main class="hs-page overlay-content" style="width:100%;height:844px"></main>', script, width, 844, theme)
