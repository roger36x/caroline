"""项目记忆弹窗与会话正文计算样式一致，不访问真实会话或记忆。"""
import json

import pytest
from frontend_context_webkit import ROOT, function, webkit, pytestmark  # noqa: F401


@pytest.mark.parametrize('windows', [False, True])
@pytest.mark.parametrize('theme,width,lang,extras', [
    ('dark', 1200, 'zh', True), ('light', 1200, 'en', True),
    ('dark', 390, 'zh', True), ('light', 320, 'en', True),
    ('dark', 1200, 'zh', False), ('light', 390, 'en', False),
])
def test_memory_matches_chat_computed_typography(webkit, theme, width, lang, extras, windows):
    css = '\n'.join((ROOT / 'frontend' / name).read_text() for name in (
        'chat-reading-spacing.css',)) if extras else ''
    markdown = (ROOT / 'frontend/vendor/markdown-it.min.js').read_text()
    memory = (ROOT / 'frontend/app-settings-memory.js').read_text()
    strip = next(line for line in memory.splitlines() if line.startswith('function _stripFm('))
    production = '\n'.join(function(file, name) for file, names in [
        ('app-core.js', ['escapeHtml']),
        ('app-settings-memory.js', ['projectMemoryBodyHtml', 'projectMemoryReaderHtml']),
    ] for name in names)
    script = markdown + '\n' + strip + '\n' + production + '\n' + (
        'document.documentElement.classList.toggle("os-windows",' + json.dumps(windows) + ');\n' + 'const extraCss=' + json.dumps(css) + ';\nconst language=' + json.dumps(lang) + ';\n') + r'''
const md=window.markdownit({html:false});
const assert=(ok,label)=>{if(!ok)throw Error(label);};
async function run(){
 document.documentElement.lang=language;
 const style=document.createElement('style');style.textContent=extraCss;document.head.appendChild(style);
 const text='# 大标题\n\n示例正文 **加粗**、[链接](https://example.com) 与 `inline-code`。\n\n'+
  '## 项目概况\n\n第二段。\n\n### 小节\n\n#### 四级标题\n\n'+
  '- 列表项\n\n  松散列表段落。\n\n  - 嵌套项\n\n'+
  '1. 有序项\n2. 第二项\n\n> 引用。\n\n'+
  '```text\n'+('long-code-'.repeat(120))+'\n```\n\n'+
  '| 名称 | 说明 |\n| --- | --- |\n| 测试 | 内容 |';
 const chat=document.querySelector('#chat');chat.innerHTML=md.render(text);
 const reader=document.querySelector('.wf-memory-view');
 reader.innerHTML=projectMemoryReaderHtml({id:'demo',name:'项目名称'}, {updated:'2026-11-17',id:'fixture'},text);
 const prose=reader.querySelector('.wf-memory-body');
 const props=['fontFamily','fontSize','fontWeight','lineHeight','color','letterSpacing',
  'marginTop','marginBottom','paddingTop','paddingBottom','paddingLeft',
  'borderBottomWidth','borderBottomColor','backgroundColor','whiteSpace','wordBreak','display','gap'];
 // 外层只比较文字属性，弹窗保留自己的列宽和外边距。
 for(const prop of props.slice(0,6))assert(getComputedStyle(chat)[prop]===getComputedStyle(prose)[prop],'body '+prop);
 for(const selector of ['p','h1','h2','h3','h4','ul','ol','li','li p','li ul','strong','a','code','pre','pre code','blockquote','table','th','td']){
  const a=chat.querySelector(selector),b=prose.querySelector(selector);
  assert(a&&b,'fixture '+selector);
  for(const prop of props)assert(getComputedStyle(a)[prop]===getComputedStyle(b)[prop],selector+' '+prop+': '+getComputedStyle(a)[prop]+' != '+getComputedStyle(b)[prop]);
 }
 const title=reader.querySelector('.wf-memory-heading h1');
 for(const prop of ['fontFamily','fontSize','fontWeight','lineHeight','color'])
  assert(getComputedStyle(title)[prop]===getComputedStyle(chat.querySelector('h1'))[prop],'project heading '+prop);
 assert(prose.scrollWidth<=prose.clientWidth+1,'no horizontal overflow');
 assert(!reader.querySelector('[contenteditable],textarea'),'read only');
}
'''
    webkit('<div class="hs-page" style="position:absolute;visibility:hidden"><div class="hs-stream">'
           '<div id="chat" class="hs-text md"></div></div></div>'
           '<article class="wf-memory-view" style="width:calc(100% - 40px)"></article>',
           script, width, 844, theme)
