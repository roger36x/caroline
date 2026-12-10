"""Conversation reading styles tune normal text without changing other UI or Windows."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / 'frontend'
SPACING = (FRONT / 'chat-reading-spacing.css').read_text(encoding='utf-8')
MARKUP = '''<div class="hs-page"><div class="hs-stream">
<div class="hs-text md" id="answer"><p id="paragraph">这正好回到你的第一个问题。界面布局不仅需要清晰，也需要让连续几行文字成为一个完整的段落。行内更紧凑，段落之间留出明确的停顿。</p>
<p id="following"><span id="line-first">同一段的第一行。</span><br><span id="line-second">第二行含<a id="link" href="#example">链接</a>与<code id="inline-code">inline</code>。</span></p>
<ul id="list"><li id="item">收口4项，归并3项。</li><li><p id="loose">更新8项过时状态，保留44项真实待办。</p><p id="second">多段列表项保留内部层次。</p><ul id="nested"><li>嵌套项目保持独立缩进。</li></ul></li></ul>
<h2 id="heading">离“大部分入口”还很远</h2><p>这一段延续讨论，不改字号或字重。<strong id="bold">重点仍保留原来的强调</strong>，调整的只是阅读节奏。</p>
<ol id="ordered"><li>有序列表为两位数序号多留缩进。</li></ol><h5 id="small-heading">次级标题保留基准行高</h5><pre class="cd-code" id="code"><code id="code-text">print("spacing")</code></pre><p id="last">最后一段不额外推远底部操作栏。</p></div>
<div class="hs-bubble"><div class="hs-u-body md"><p id="user">用户气泡保持原样。</p></div></div>
<div class="hs-proc-body"><div class="hs-think-body md"><p id="process">工具过程保持原样。</p></div></div>
<div class="hs-text hs-lead md"><p id="lead">过程引子保持原样。</p></div>
<div class="hs-text" id="streaming">流式正文 Streaming text。</div>
</div><div class="hs-agv-result"><div class="hs-text md" id="agent"><p>子代理结果使用相同阅读节奏。</p></div></div></div>
<div class="wf-memory-view"><div class="hs-text md" id="memory"><p>项目记忆第一段。</p><p>第二段。</p></div></div>
<div class="md"><p id="outside">其他Markdown不受影响。</p></div>'''


def test_reading_tuning_is_scoped_and_preserves_desktop_metrics():
    declarations = re.sub(r'/\*.*?\*/', '', SPACING, flags=re.S)
    for forbidden in ('letter-spacing:', 'font-family:', 'opacity:'):
        assert forbidden not in declarations
    assert re.findall(r'(?<![\w-])width:\s*', declarations) == []
    assert re.findall(r'\bfont-size:\s*([^;]+);', declarations) == ['15px', '16.5px']
    mobile = re.search(r'@media ([^{}]+)\{\s*([^{}]+)\{([^{}]+)\}\s*\}', declarations)
    assert mobile
    assert mobile[1].strip() == '(pointer: coarse) and (max-width: 820px), (pointer: coarse) and (max-height: 520px)'
    assert mobile[2].strip() == ':where(html:not(.os-windows)) .hs-page .hs-text:not(.hs-lead)'
    assert [s.strip() for s in mobile[3].split(';') if s.strip()] == [
        'font-size: 16.5px', '--hs-mobile-read-line-height: 24px', '--hs-mobile-read-gap: 14.5px',
        '--hs-mobile-list-indent: 24px', '--hs-mobile-ordered-indent: 32px', '--hs-mobile-item-indent: 0px',
        '--hs-mobile-list-after: 0px', '--hs-mobile-heading-top: 8px', '--hs-mobile-subheading-top: 4px']
    # 手机收紧值只经变量下发；桌面与项目记忆沿用回退值。
    for rule in ('margin-block: 0 var(--hs-mobile-list-after, .75rem);',
                 'padding-inline-start: var(--hs-mobile-list-indent, 2rem);',
                 'padding-inline-start: var(--hs-mobile-ordered-indent, 2rem);',
                 'padding-inline-start: var(--hs-mobile-item-indent, .5rem);',
                 'margin-block: var(--hs-mobile-heading-top, .75rem) -.25rem;',
                 'margin-block: var(--hs-mobile-subheading-top, .5rem) -.25rem;'):
        assert declarations.count(rule) == 1, rule
    assert re.findall(r'\bfont-weight:\s*([^;]+);', declarations) == ['400']
    assert re.findall(r'\bcolor:\s*([^;]+);', declarations) == ['#efefef', 'var(--ink-91)', '#191919']
    assert '--hs-read-leading: 1.5;' in declarations
    assert '--hs-read-leading: 1.6;' in declarations
    assert '--hs-leading-trim: .05;' in declarations
    assert 'grid-template-columns: minmax(0, 1fr);' in declarations
    assert 'gap: .75rem;' in declarations
    assert 'gap: var(--hs-mobile-read-gap, 11.25px);' in declarations
    assert 'li > ul' in declarations
    html = (FRONT / 'index.html').read_text(encoding='utf-8')
    assert html.index('href="/chat-reading-spacing.css"') > html.index('href="/vendor/github-dark.min.css"')
    selectors = re.findall(r'([^{}]+)\{', declarations.replace(mobile[0], ''))
    for group in selectors:
        assert all(s.strip().startswith(':where(html:not(.os-windows))') for s in re.split(r',\s*(?=:where)', group))


def test_windows_platform_marker_is_set_before_spacing_load():
    html = (FRONT / 'index.html').read_text(encoding='utf-8')
    script = next(s for s in re.findall(r'<script>(.*?)</script>', html, re.S) if 'os-windows' in s)
    assert html.index(script) < html.index('href="/chat-reading-spacing.css"')
    cases = [({'userAgent': 'Windows NT 10.0'}, True),
             ({'userAgentData': {'platform': 'Windows'}, 'userAgent': 'other'}, True),
             ({'userAgent': 'Macintosh'}, False), ({'userAgent': 'iPhone'}, False)]
    for navigator, expected in cases:
        code = ('const navigator=' + json.dumps(navigator) + ';const window={};'
                'const classes=new Set();const document={documentElement:{className:"",classList:{add:s=>classes.add(s)}}};'
                + script + ';console.log(JSON.stringify(classes.has("os-windows")));')
        result = subprocess.run(['node', '-e', code], capture_output=True, text=True, check=True)
        assert json.loads(result.stdout) == expected


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('swiftc'), reason='Requires native WebKit')
def test_native_webkit_desktop_mobile_and_both_themes(tmp_path):
    base = (FRONT / 'style.css').read_text(encoding='utf-8')
    script = '''
window.onload=()=>{
 const results=[];
 // A desktop WKWebView cannot supply a coarse primary pointer; simulate only that media feature.
 // Keep the viewport conditions real and also measure original CSS at the same narrow/short widths.
 const viewports=[[390,844,false],[1280,800,false],[900,390,false],[390,844,true],[900,390,true],[1280,800,true]];
 for(const platform of ['', 'os-windows']) for(const theme of ['cyan','light']) for(const [width,height,touch] of viewports) for(const language of ['zh','en','ja','ko']) {
  const f=document.createElement('iframe'); f.style.width=width+'px'; f.style.height=height+'px'; document.body.appendChild(f);
  const d=f.contentDocument; d.open(); d.write('<!doctype html><html lang="'+language+'" class="'+platform+'" data-theme="'+theme+'"><style>'+BASE+'</style>'+MARKUP+'</html>');d.close();
  const ids=['answer','paragraph','following','line-first','line-second','link','inline-code','list','item','loose','second','nested','ordered','heading','small-heading','bold','code','code-text','last','user','process','lead','streaming','agent','memory','outside'];
  const metric=()=>Object.fromEntries(ids.map(id=>{const el=d.getElementById(id),s=f.contentWindow.getComputedStyle(el),r=el.getBoundingClientRect();
    return [id,{size:s.fontSize,weight:s.fontWeight,family:s.fontFamily,line:s.lineHeight,color:s.color,tracking:s.letterSpacing,top:s.marginTop,bottom:s.marginBottom,padding:s.paddingLeft,width:s.width,display:s.display,gap:s.rowGap,y:r.y,end:r.bottom}]}));
  const before=metric();const style=d.createElement('style');
  style.textContent=touch ? SPACING.replaceAll('(pointer: coarse)', '(min-width: 0px)') : SPACING;
  d.head.appendChild(style);
  results.push({platform,theme,language,width:f.contentWindow.innerWidth,height:f.contentWindow.innerHeight,touch,before,after:metric()});f.remove();
 }
 window.webkit.messageHandlers.result.postMessage(results);
};'''.replace('BASE', json.dumps(base)).replace('MARKUP', json.dumps(MARKUP)).replace('SPACING', json.dumps(SPACING))
    page = tmp_path / 'spacing.html'
    page.write_text('<!doctype html><meta charset="utf-8"><script>'+script+'</script>', encoding='utf-8')
    binary = tmp_path / 'spacing'
    subprocess.run(['swiftc', str(ROOT / 'caroline/tests/fixtures/chat_latency_webkit.swift'), '-o', str(binary)], capture_output=True, text=True, check=True, timeout=90)
    result = subprocess.run([str(binary), str(page)], capture_output=True, text=True, timeout=55)
    assert result.returncode == 0, result.stderr
    metrics = json.loads(result.stdout)
    assert len(metrics) == 96
    for case in metrics:
        mobile = case['touch'] and (case['width'] <= 820 or case['height'] <= 520)
        before, after = case['before'], case['after']
        if case['platform'] == 'os-windows':
            assert after == before, (case['theme'], case['language'], case['width'])
            continue
        softened = {'answer', 'paragraph', 'following', 'line-first', 'line-second', 'small-heading',
                    'list', 'item', 'loose', 'second', 'nested', 'ordered', 'last', 'streaming', 'agent'}
        expected = 'rgb(25, 25, 25)' if case['theme'] == 'light' else 'rgb(239, 239, 239)'
        for id in before:
            for key in ('family', 'tracking'):
                assert after[id][key] == before[id][key], (case['theme'], case['width'], id, key)
            target_color = expected if id in softened else before[id]['color']
            if id == 'bold':
                target_color = 'rgb(30, 30, 30)' if case['theme'] == 'light' else 'rgb(237, 237, 237)'
            assert after[id]['color'] == target_color, id
        for id in ('answer', 'paragraph', 'following', 'link', 'bold', 'item', 'streaming', 'agent'):
            assert after[id]['size'] == ('16.5px' if mobile else '15px'), id
        for id in ('heading', 'inline-code', 'memory'):
            assert after[id]['size'] == before[id]['size'], id
        for id in ('answer', 'paragraph', 'following', 'link', 'item', 'loose', 'streaming', 'agent'):
            assert after[id]['weight'] == '400', id
        for id in ('heading', 'bold', 'memory'):
            assert after[id]['weight'] == before[id]['weight'], id
        for id in ('user','process','lead','outside','code','code-text'):
            props = ('size','family','line','color','padding')
            if id not in ('code','code-text'):
                props += ('weight','top','bottom')
            for prop in props:
                assert after[id][prop] == before[id][prop], (id,prop,before[id],after[id])
        baseline = 1.5 if case['language'] == 'en' else 1.6
        for id in ('answer','paragraph','agent','streaming','memory','small-heading'):
            unchanged = id in ('memory', 'small-heading')
            ratio = baseline if unchanged else baseline - .05
            expected_line = 24 if mobile and not unchanged else float(after[id]['size'][:-2]) * ratio
            assert float(after[id]['line'][:-2]) == pytest.approx(expected_line, abs=.01), id
        line_advance = after['line-second']['y'] - after['line-first']['y']
        assert line_advance == pytest.approx(float(after['following']['line'][:-2]), abs=1)
        assert after['answer']['width'] == before['answer']['width']
        assert after['answer']['display'] == 'grid'
        expected_gap = 14.5 if mobile else 11.25
        assert after['answer']['gap'] == after['agent']['gap'] == f'{expected_gap}px'
        assert after['memory']['gap'] == '12px'
        assert after['following']['y'] - after['paragraph']['end'] == pytest.approx(expected_gap, abs=.02)
        assert after['list']['y'] - after['following']['end'] == pytest.approx(expected_gap, abs=.02)
        assert after['list']['display'] == 'flex'
        assert after['list']['gap'] == '4px'
        assert after['list']['bottom'] == ('0px' if mobile else '12px')
        assert after['list']['padding'] == ('24px' if mobile else '32px')
        assert after['ordered']['padding'] == '32px'
        assert after['item']['padding'] == ('0px' if mobile else '8px')
        assert after['item']['top'] == '0px'
        assert after['loose']['bottom'] == '0px'
        assert after['second']['top'] == '0px'
        assert after['nested']['top'] == '4px'
        assert after['nested']['bottom'] == '0px'
        assert after['nested']['padding'] == ('24px' if mobile else '32px')
        assert after['heading']['top'] == ('8px' if mobile else '12px')
        assert after['heading']['y'] - after['list']['end'] == pytest.approx(22.5 if mobile else 35.25, abs=.02)
        assert after['heading']['bottom'] == '-4px'
        assert float(after['heading']['line'][:-2]) == pytest.approx(float(after['heading']['size'][:-2])*1.5, abs=.01)
        assert after['last']['bottom'] == '0px'
