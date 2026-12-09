"""Computed phone typography for main workbench surfaces and isolated built-in apps."""
import json
from pathlib import Path
import re

import pytest

from frontend_context_webkit import pytestmark as _native_webkit, webkit  # noqa: F401

FRONT = Path(__file__).resolve().parents[2] / 'frontend'


# Use real component selectors with synthetic content. Coarse input is simulated
# in isolated viewport documents; no real sessions or files are opened.
HARNESS = '''
const phone = [390, 844, true, ''];
const landscape = [860, 400, true, ''];
const mac = [390, 844, false, ''];
const shortMac = [860, 400, false, ''];
const win = [390, 844, true, 'os-windows'];
function probe(css, body, [width, height, coarse, platform], expected) {
  const frame = document.createElement('iframe');
  frame.style.cssText = `position:fixed;left:0;top:0;width:${width}px;height:${height}px;border:0;`;
  document.body.appendChild(frame);
  const d = frame.contentDocument;
  d.open();
  d.write('<!doctype html><html class="' + platform + '"><head><style>'
    + (coarse ? css.replaceAll('(pointer: coarse)', '(min-width: 0px)') : css)
    + '</style></head><body>' + body + '</body></html>');
  d.close();
  for (const [sel, properties] of Object.entries(expected)) {
    const el = d.querySelector(sel);
    if (!el) throw Error('missing ' + sel);
    const s = frame.contentWindow.getComputedStyle(el);
    for (const [p, value] of Object.entries(properties)) {
      if (s[p] !== value) throw Error(`${sel} ${p}: ${s[p]} != ${value} at ${width}/${height}/${coarse}/${platform}`);
    }
  }
  frame.remove();
}
'''


@pytest.mark.desktop
@_native_webkit
def test_native_workbench_phone_information_and_document_surfaces(webkit):
    markup = '''
<section class="hs-page hs-sit-compact"><aside class="hs-sit" style="display:block">
  <section class="hs-sit-sec"><button class="hs-sit-head hs-sit-artifact-head"><h2>最近制品</h2></button>
  <button class="hs-sit-artifact">长文件名示例.md</button><button class="hs-sit-artifact-more">查看全部</button></section>
  <section class="hs-sit-sec hs-sit-records"><h2 class="hs-sit-records-title">项目与记录</h2>
  <button class="hs-sit-project">示例<span class="hs-sit-branch">分支</span></button>
  <button class="hs-sit-task-row">任务</button><button class="hs-sit-sec hs-sit-changes"><span class="hs-sit-change-title">变更</span><span class="hs-sit-change-stat">+20 -10</span></button>
  <div class="appr-item"><div class="appr-copy"><b>审批</b></div></div></section>
</aside><div class="hs-rv"><input class="hs-rv-filter"><div class="hs-rv-fp">main.js</div></div>
  <div class="hs-lr-content">飞书引用</div></section>
<div class="wf-memory-view"><div class="wf-memory-body hs-text md"><p>项目记忆</p></div></div>
<div id="asset-body" class="md"><div class="asset-reading"><p>文档</p></div></div>
<div class="wf-task-markdown"><div class="md">任务详情</div></div>
<div class="settings-center-live"><div class="sm-nav-row">设置</div></div>
<div class="resource-center"><div class="ap-rname">应用</div><div class="arr-copy"><b>安排</b></div></div>
<label class="arr-field"><input></label><div class="fa-tab">项目</div>'''
    webkit(markup, HARNESS + '''
function run() {
  const css = document.querySelector('style').textContent;
  const body = [...document.body.children].filter(el => el.tagName !== 'SCRIPT').map(el => el.outerHTML).join('');
  const sizes = values => Object.fromEntries(Object.entries(values).map(([s,v]) => [s, {fontSize: v + 'px'}]));
  const changed = sizes({'.hs-sit-artifact-head h2':16, '.hs-sit-artifact':15, '.hs-sit-project':15,
    '.hs-sit-branch':13, '.hs-sit-artifact-more':13, '.hs-sit-task-row':15, '.hs-sit-change-stat':13, '.appr-copy b':13,
    '.hs-rv-filter':16, '.hs-rv-fp':15, '.hs-lr-content':16.5, '.asset-reading':16.5,
    '.wf-task-markdown .md':16.5, '.sm-nav-row':16, '.ap-rname':16, '.arr-copy b':16, '.arr-field input':16, '.fa-tab':15});
  changed['.wf-memory-view .hs-text'] = {fontSize:'16.5px', lineHeight:'24px', gap:'14.5px'};
  const unchanged = sizes({'.hs-sit-artifact-head h2':14.5, '.hs-sit-artifact':13, '.hs-sit-project':12,
    '.hs-sit-branch':10.5, '.hs-sit-artifact-more':11.5, '.hs-sit-task-row':13, '.hs-sit-change-stat':11.5, '.appr-copy b':11.5,
    '.hs-rv-filter':12, '.hs-rv-fp':12, '.hs-lr-content':13, '.sm-nav-row':14, '.ap-rname':13.5, '.arr-copy b':14});
  for (const layout of [phone, landscape]) probe(css, body, layout, changed);
  for (const layout of [mac, shortMac]) probe(css, body, layout, unchanged);
  probe(css, body, win, {...unchanged, '.hs-rv-filter': {fontSize:'16px'}}); // existing iOS-style input guard
}
''')


@pytest.mark.desktop
@_native_webkit
def test_native_built_in_phone_apps_keep_independent_layouts(webkit):
    def inline_style(name):
        return re.search(r'<style>(.*?)</style>', (FRONT / 'pages' / name).read_text(), re.S)[1]

    cases = [
        ('files.html', '<div id="search-field"><input id="q"></div><div class="row">文件</div>'
         '<div class="tab">文件</div><div id="bar"><button id="btn-diff">差异</button></div>'
         '<div id="mobile-ed-stage"><textarea id="mobile-input"></textarea></div>',
         {'#q': {'fontSize': '16px', 'transform': 'none'}, '.row': {'fontSize': '15px', 'minHeight': '34px'},
          '.tab': {'fontSize': '14px'}, '#btn-diff': {'fontSize': '14px'}, '#mobile-input': {'fontSize':'16px'}},
         {'.row': {'fontSize': '13px', 'minHeight': '27px'}, '.tab': {'fontSize': '12px'},
          '#btn-diff': {'fontSize': '11.5px'}, '#mobile-input': {'fontSize':'16px'}}),
        ('file-browser.html', '<article class="doc">正文 <code>text</code><pre><code>code</code></pre></article>'
         '<div id="fbr-toolbar"><button id="open-app">打开</button></div><div class="source">代码</div>',
         {'.doc': {'fontSize': '16.5px', 'lineHeight':'24px'}, '.doc pre code': {'fontSize':'12px'},
          '#fbr-toolbar': {'fontSize':'15px'}, '#open-app': {'fontSize':'13px'}, '.source': {'fontSize':'12px'}},
         {'.doc': {'fontSize': '14px'}, '#fbr-toolbar': {'fontSize':'13px'}, '#open-app': {'fontSize':'12px'}}),
        ('notepad.html', '<div class="app stack-layout"><div class="ni-title">标题</div><div class="editor">正文</div></div>',
         {'.ni-title': {'fontSize': '15px'}, '.editor': {'fontSize':'16.5px'}},
         {'.ni-title': {'fontSize': '13px'}, '.editor': {'fontSize':'16px'}}),
        ('taskpaper.html', '<div class="side-row">清单</div><div class="item lv2">子任务</div>',
         {'.side-row': {'fontSize': '16px'}, '.item': {'fontSize':'16.5px'}},
         {'.side-row': {'fontSize': '14.5px'}, '.item': {'fontSize':'14.5px'}}),
        ('excalidraw.html', '<div class="cv-name">画布</div><div class="cv-meta">日期</div>',
         {'.cv-name': {'fontSize': '15px'}, '.cv-meta': {'fontSize':'13px'}},
         {'.cv-name': {'fontSize': '13.44px'}, '.cv-meta': {'fontSize':'11.52px'}}),
    ]
    bundle = []
    for name, markup, mobile, baseline in cases:
        css = inline_style(name)
        if name == 'file-browser.html':
            css = (FRONT / 'file-browser-toolbar.css').read_text() + css
        bundle.append((css, markup, mobile, baseline))
    webkit('', HARNESS + 'const cases = ' + json.dumps(bundle) + ''';
function run() {
  for (const [css, body, expected, baseline] of cases) {
    for (const layout of [phone, landscape]) probe(css, body, layout, expected);
    for (const layout of [mac, shortMac, win]) probe(css, body, layout, baseline);
  }
}
''')
